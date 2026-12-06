"""Local channel manager supervisor; UI and Google workers have separate sandboxes."""
import hashlib
import hmac
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import select
import signal
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlsplit

SCRIPTS = Path(__file__).resolve().parent
ASSETS = SCRIPTS.parent / 'assets/channel-manager'
CLEAN_ENV = {'PATH': '/usr/bin:/bin', 'LANG': 'en_US.UTF-8'}
ACTIVE = {'starting', 'authorizing', 'preview', 'saving'}


class ManagerError(Exception):
    pass


def require(value, message):
    if not value:
        raise ManagerError(message)


def google_url(value):
    require(isinstance(value, str) and len(value) <= 8192, 'Invalid Google authorization address.')
    parts = urlsplit(value)
    require(parts.scheme == 'https' and parts.netloc == 'accounts.google.com' and
            parts.path == '/o/oauth2/v2/auth' and not parts.fragment, 'Invalid Google authorization address.')
    return value


def open_browser(url):
    result = subprocess.run(['/usr/bin/open', url], env=CLEAN_ENV, capture_output=True, timeout=10)
    require(result.returncode == 0, 'Could not open the system browser. Try the setup action again.')


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class LocalAdapter:
    def __init__(self, home, root):
        self.home, self.root = home, root
        self.helper = load_module('channel_manager_setup', SCRIPTS / 'setup.py')
        require(self.helper.hashes(root) == self.helper.hashes(self.helper.PAYLOAD), 'Update the connector before opening the channel manager.')

    def connections(self):
        return self.helper.rpc(self.root, [('list_connections', {})], offline=True)['results'][0]

    def authorize(self, publishing):
        command = [sys.executable, '-I', '-B', str(SCRIPTS / 'setup.py'), 'connect', '--home', str(self.home),
                   '--plugin-managed', '--allow-google']
        if publishing:
            command.append('--publishing')
        return subprocess.Popen(command, env=CLEAN_ENV, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True, bufsize=1)

    def open_google(self, url):
        open_browser(google_url(url))


def channel_rows(value):
    require(isinstance(value, dict) and isinstance(value.get('channels'), list) and len(value['channels']) <= 1000,
            'The saved channel list could not be read.')
    rows = []
    for row in value['channels']:
        require(isinstance(row, dict) and re.fullmatch(r'UC[A-Za-z0-9_-]{22}', row.get('channel_id', '')) and
                isinstance(row.get('title'), str) and len(row['title']) <= 512 and
                isinstance(row.get('publishing_authorized'), bool), 'Invalid saved channel identity.')
        rows.append({key: row.get(key) for key in ('channel_id', 'title', 'publishing_authorized', 'authorized_on')})
    return sorted(rows, key=lambda row: row['title'].casefold())


class Manager:
    def __init__(self, adapter):
        self.adapter = adapter
        self.lock = threading.RLock()
        self.job = None

    def channels(self):
        value = self.adapter.connections()
        return {'channels': channel_rows(value), 'client_configured': bool(value.get('client_configured'))}

    def state(self):
        with self.lock:
            if self.job is None:
                return {'phase': 'idle'}
            return {key: value for key, value in self.job.items()
                    if key in ('phase', 'message', 'publishing', 'channel', 'confirmation', 'upgrade')}

    def begin(self, publishing):
        require(isinstance(publishing, bool), 'Choose an access level.')
        with self.lock:
            require(not self.job or self.job['phase'] not in ACTIVE, 'Finish or cancel the current connection first.')
            require(self.channels()['client_configured'], 'Provision your Desktop OAuth app locally before adding a channel.')
            process = self.adapter.authorize(publishing)
            job = {'phase': 'starting', 'publishing': publishing, 'process': process}
            self.job = job
            threading.Thread(target=self._watch, args=(job,), daemon=True).start()
        return self.state()

    def _watch(self, job):
        try:
            for line in job['process'].stdout:
                require(len(line) <= 16384, 'Connection response exceeded its limit.')
                event = json.loads(line)
                with self.lock:
                    if self.job is not job or job.get('cancelled'):
                        continue
                    if event.get('event') == 'authorization_url':
                        job['url'] = google_url(event.get('url'))
                        job['phase'] = 'authorizing'
                        self.adapter.open_google(job['url'])
                    elif event.get('event') == 'confirm_channels':
                        candidates = event.get('channels')
                        require(isinstance(candidates, list) and len(candidates) == 1,
                                'Choose one Google channel or Brand Account per connection.')
                        require(event.get('publishing_authorized') is job['publishing'], 'Google returned an unexpected access level.')
                        channel = candidates[0]
                        require(isinstance(channel, dict) and re.fullmatch(r'UC[A-Za-z0-9_-]{22}', channel.get('channel_id', '')) and
                                isinstance(channel.get('title'), str) and len(channel['title']) <= 512, 'Invalid channel preview.')
                        existing = next((row for row in self.channels()['channels'] if row['channel_id'] == channel['channel_id']), None)
                        if existing and (existing['publishing_authorized'] or not job['publishing']):
                            job.update(phase='already_connected', cancelled=True,
                                       message='This channel is already connected with the same or stronger access. Its saved authorization was kept.')
                            self._decision(job, 'CANCEL')
                            continue
                        job.update(phase='preview', channel={'channel_id': channel['channel_id'], 'title': channel['title']},
                                   existing=existing, upgrade=bool(existing), confirmation=secrets.token_hex(24))
                    elif event.get('event') == 'connected':
                        require(job['phase'] == 'saving' and event.get('channels') == [job['channel']], 'Unexpected saved-channel response.')
                        job.update(phase='connected', message='Channel saved on this Mac.')
                    elif event.get('event') == 'error':
                        raise ManagerError('Google connection did not complete. Existing saved authorizations were kept; cancel or try again.')
                    else:
                        raise ManagerError('Unexpected connection event.')
            job['process'].wait(timeout=5)
            with self.lock:
                if job['phase'] in ACTIVE:
                    if job['phase'] == 'saving':
                        job.update(phase='uncertain', message='The save result could not be confirmed. Refresh the channel list before trying again; no additional save was sent.')
                    else:
                        job.update(phase='error', message='Connection ended before it could be confirmed. Existing saved authorizations were kept.')
        except Exception:
            with self.lock:
                if not job.get('cancelled'):
                    if job['phase'] == 'saving':
                        job.update(phase='uncertain', message='The save result could not be confirmed. Refresh the channel list before trying again; no additional save was sent.')
                    else:
                        job.update(phase='error', message='Connection could not complete safely. Existing saved authorizations were kept; try again.')
            self._stop(job)
        finally:
            with self.lock:
                job.pop('url', None)

    @staticmethod
    def _decision(job, value):
        job['process'].stdin.write(value + '\n')
        job['process'].stdin.flush()

    @staticmethod
    def _stop(job):
        process = job['process']
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)

    def confirm(self, confirmation):
        with self.lock:
            job = self.job
            require(job and job['phase'] == 'preview' and isinstance(confirmation, str) and
                    hmac.compare_digest(job['confirmation'], confirmation), 'This preview expired. Review the current connection again.')
            existing = next((row for row in self.channels()['channels'] if row['channel_id'] == job['channel']['channel_id']), None)
            require(existing == job['existing'], 'The saved channel changed after preview. Cancel and start again.')
            require(not existing or job['publishing'] and not existing['publishing_authorized'], 'The existing authorization must be kept.')
            job['phase'] = 'saving'
            self._decision(job, json.dumps({'action': 'CONNECT', 'expected': {job['channel']['channel_id']: existing}}))
            return self.state()

    def cancel(self):
        with self.lock:
            if not self.job or self.job['phase'] not in ACTIVE:
                return self.state()
            require(self.job['phase'] != 'saving', 'Saving is in progress. Wait for its result.')
            job = self.job
            job.update(phase='cancelled', cancelled=True, message='Connection cancelled. Existing saved authorizations were kept.')
        self._stop(job)
        return self.state()

    def shutdown(self):
        with self.lock:
            job = self.job
            if not job:
                return
            job['cancelled'] = True
        self._stop(job)

    def handle(self, operation, arguments):
        require(isinstance(arguments, dict), 'Invalid manager request.')
        if operation == 'channels' and not arguments:
            return self.channels()
        if operation == 'state' and not arguments:
            return self.state()
        if operation == 'begin' and set(arguments) == {'publishing'}:
            return self.begin(arguments['publishing'])
        if operation == 'confirm' and set(arguments) == {'confirmation'}:
            return self.confirm(arguments['confirmation'])
        if operation == 'cancel' and not arguments:
            return self.cancel()
        if operation == 'reopen' and not arguments:
            with self.lock:
                require(self.job and self.job['phase'] == 'authorizing', 'No Google sign-in is pending.')
                self.adapter.open_google(self.job['url'])
                return self.state()
        if operation == 'close' and not arguments:
            self.cancel()
            return {'closed': True}
        raise ManagerError('Unsupported manager operation.')


def ui_profile(scratch, root):
    sub = lambda path: '(subpath ' + json.dumps(str(path)) + ')'
    reads = [Path(p) for p in ('/System', '/Library', '/usr', '/bin', '/sbin', '/dev', '/private/etc')]
    reads += [SCRIPTS, ASSETS, scratch, Path(sys.base_prefix).resolve()]
    return '\n'.join(['(version 1)', '(deny default)', '(allow sysctl-read mach-lookup ipc-posix-shm)',
        '(allow signal process-info* (target same-sandbox))', '(allow file-read-metadata file-test-existence)',
        '(allow file-read* (literal "/"))', '(allow file-read* file-map-executable ' + ' '.join(sub(p) for p in reads) + ')',
        '(deny file-read* ' + sub(root) + ')', '(allow file-write* ' + sub(scratch) + ')',
        '(allow process-exec (literal ' + json.dumps(str(Path(sys.executable).resolve())) + '))',
        '(allow network-bind (local tcp "localhost:*"))', '(allow network-inbound (local tcp "localhost:*"))'])


def verify_package():
    plugin = SCRIPTS.parents[2]
    for line in (plugin / 'SHA256SUMS').read_text().splitlines():
        digest, name = line.split('  ', 1)
        require(not Path(name).is_absolute() and '..' not in Path(name).parts, 'Invalid package manifest.')
        path = plugin / name
        require(not path.is_symlink() and hashlib.sha256(path.read_bytes()).hexdigest() == digest, 'The manager package changed; review it before running.')


def _run(home, root, *, open_window=True, control_fd=None):
    verify_package()
    manager = Manager(LocalAdapter(home, root))
    manager.channels()
    with tempfile.TemporaryDirectory(prefix='adovo-channel-manager-') as temporary:
        request_read, request_write = os.pipe()
        response_read, response_write = os.pipe()
        process = subprocess.Popen(['/usr/bin/sandbox-exec', '-p', ui_profile(Path(temporary).resolve(), root),
            sys.executable, '-I', '-B', str(SCRIPTS / 'manager_http.py'), str(request_write), str(response_read)],
            env={**CLEAN_ENV, 'TMPDIR': temporary}, pass_fds=(request_write, response_read),
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        os.close(request_write)
        os.close(response_read)
        token = secrets.token_urlsafe(32)
        ready = False
        try:
            with os.fdopen(request_read) as reader, os.fdopen(response_write, 'w', buffering=1) as writer:
                last_activity = time.monotonic()
                while process.poll() is None:
                    if not select.select([reader], [], [], 1)[0]:
                        if time.monotonic() - last_activity > 3600 and manager.state()['phase'] not in ACTIVE:
                            break
                        continue
                    line = reader.readline(8193)
                    if not line or len(line) > 8192:
                        break
                    closing = False
                    try:
                        value = json.loads(line)
                        require(set(value) == {'operation', 'arguments'}, 'Invalid local UI request.')
                        if not ready:
                            require(value['operation'] == 'ready' and set(value['arguments']) == {'port'}, 'Invalid UI initialization.')
                            port = value['arguments']['port']
                            require(type(port) is int and 1024 <= port <= 65535, 'Invalid local UI port.')
                            url = 'http://127.0.0.1:' + str(port) + '/#key=' + token
                            result = {'key': token}
                            if open_window:
                                open_browser(url)
                            if control_fd is not None:
                                with os.fdopen(control_fd, 'w') as handle:
                                    handle.write(json.dumps({'url': url}) + '\n')
                                control_fd = None
                            ready = True
                            print(json.dumps({'event': 'channel_manager_ready', 'opened_in_system_browser': open_window}), flush=True)
                        else:
                            result = manager.handle(value['operation'], value['arguments'])
                            closing = bool(result.get('closed'))
                            if value['operation'] != 'state':
                                last_activity = time.monotonic()
                        response = {'ok': True, 'result': result}
                    except ManagerError as error:
                        response = {'ok': False, 'error': str(error)}
                    except Exception:
                        response = {'ok': False, 'error': 'The local manager request could not complete safely.'}
                    writer.write(json.dumps(response) + '\n')
                    if closing:
                        break
        finally:
            manager.shutdown()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait(timeout=5)
            if control_fd is not None:
                os.close(control_fd)
        require(ready, 'The local channel manager could not start safely. Check package files and macOS sandbox availability.')


def run(home, root, *, open_window=True, control_fd=None):
    previous = None
    if threading.current_thread() is threading.main_thread():
        def stop(signum, frame):
            raise KeyboardInterrupt
        previous = signal.signal(signal.SIGTERM, stop)
    try:
        _run(home, root, open_window=open_window, control_fd=control_fd)
    except KeyboardInterrupt:
        pass
    finally:
        if previous is not None:
            signal.signal(signal.SIGTERM, previous)
