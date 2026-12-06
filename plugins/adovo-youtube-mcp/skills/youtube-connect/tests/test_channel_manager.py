"""Fake-only manager flows, credential boundaries and conditional channel saves."""
from contextlib import redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
import queue
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

SKILL = Path(__file__).resolve().parents[1]
def load(name, relative):
    spec = importlib.util.spec_from_file_location(name, SKILL / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
manager = load('manager_fixture', 'scripts/channel_manager.py')
http = load('manager_http_fixture', 'scripts/manager_http.py')
yt = load('manager_youtube_fixture', 'assets/connector/youtube_mcp.py')
A, B = 'UC' + 'a' * 22, 'UC' + 'b' * 22


class Events:
    def __init__(self):
        self.queue = queue.Queue()
    def __iter__(self):
        return self
    def __next__(self):
        value = self.queue.get(timeout=5)
        if value is None:
            raise StopIteration
        return json.dumps(value) + '\n'


class FakeProcess:
    def __init__(self, adapter, publishing):
        self.adapter, self.publishing = adapter, publishing
        self.stdout = Events()
        self.stdin = self
        self.returncode = None
        self.done = threading.Event()
        self.decisions = []
        self.channel = {'channel_id': B, 'title': 'Fake new channel'}
        self.stdout.queue.put({'event': 'authorization_url', 'url': adapter.url})
    def write(self, line):
        self.decisions.append(line.strip())
        if line.strip() == 'CANCEL':
            self.finish(1)
            return
        decision = json.loads(line)
        assert decision['action'] == 'CONNECT'
        self.adapter.rows = [row for row in self.adapter.rows if row['channel_id'] != self.channel['channel_id']]
        self.adapter.rows.append({**self.channel, 'authorized_on': 'new-fixture', 'publishing_authorized': self.publishing})
        if not self.adapter.drop_ack:
            self.stdout.queue.put({'event': 'connected', 'channels': [self.channel]})
        self.finish(0)
    def flush(self):
        pass
    def finish(self, code):
        self.returncode = code
        self.done.set()
        self.stdout.queue.put(None)
    def poll(self):
        return self.returncode
    def wait(self, timeout=None):
        if not self.done.wait(timeout):
            raise subprocess.TimeoutExpired('fake', timeout)
        return self.returncode
    def terminate(self):
        self.finish(-15)
    kill = terminate
    def preview(self, channel_id=B, title='Fake new channel'):
        self.channel = {'channel_id': channel_id, 'title': title}
        self.stdout.queue.put({'event': 'confirm_channels', 'channels': [self.channel], 'publishing_authorized': self.publishing})


class FakeAdapter:
    def __init__(self, rows=(), configured=True, drop_ack=False):
        self.rows = list(rows)
        self.configured, self.drop_ack = configured, drop_ack
        self.url = 'https://accounts.google.com/o/oauth2/v2/auth?client_id=FAKE'
        self.processes, self.opened = [], []
    def connections(self):
        return {'channels': self.rows, 'client_configured': self.configured}
    def authorize(self, publishing):
        process = FakeProcess(self, publishing)
        self.processes.append(process)
        return process
    def open_google(self, url):
        self.opened.append(manager.google_url(url))


def saved(publishing=False):
    return {'channel_id': A, 'title': 'Fake existing channel', 'authorized_on': 'old-fixture', 'publishing_authorized': publishing}


class ManagerTests(unittest.TestCase):
    def await_phase(self, instance, phase):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if instance.state()['phase'] == phase:
                return instance.state()
            time.sleep(.005)
        self.fail('Expected phase ' + phase + '; got ' + instance.state()['phase'])

    def start(self, adapter=None, publishing=False):
        adapter = adapter or FakeAdapter([saved()])
        instance = manager.Manager(adapter)
        instance.begin(publishing)
        self.await_phase(instance, 'authorizing')
        self.addCleanup(lambda: instance.cancel() if instance.state()['phase'] in manager.ACTIVE - {'saving'} else None)
        return instance, adapter, adapter.processes[-1]

    def test_new_channel_needs_exact_preview_confirmation_and_never_resaves(self):
        instance, adapter, process = self.start()
        self.assertEqual(len(adapter.opened), 1)
        self.assertNotIn('url', instance.state())
        self.assertEqual(process.decisions, [])
        process.preview(title='<script>untrusted title</script>')
        state = self.await_phase(instance, 'preview')
        with self.assertRaises(manager.ManagerError):
            instance.confirm('wrong')
        self.assertEqual(process.decisions, [])
        instance.confirm(state['confirmation'])
        self.await_phase(instance, 'connected')
        self.assertIsNone(json.loads(process.decisions[0])['expected'][B])
        with self.assertRaises(manager.ManagerError):
            instance.confirm(state['confirmation'])
        self.assertEqual(len(process.decisions), 1)
        self.assertEqual(next(row for row in adapter.rows if row['channel_id'] == A), saved())

    def test_duplicates_and_weaker_access_keep_existing_authorization(self):
        for existing, requested in ((False, False), (True, False), (True, True)):
            with self.subTest(existing=existing, requested=requested):
                instance, adapter, process = self.start(FakeAdapter([saved(existing)]), requested)
                process.preview(A, 'Fake existing channel')
                self.await_phase(instance, 'already_connected')
                self.assertEqual(adapter.rows, [saved(existing)])
                self.assertEqual(process.decisions, ['CANCEL'])

    def test_upgrade_requires_confirmation_bound_to_existing_identity(self):
        instance, adapter, process = self.start(FakeAdapter([saved()]), True)
        process.preview(A, 'Fake existing channel')
        state = self.await_phase(instance, 'preview')
        self.assertTrue(state['upgrade'])
        instance.confirm(state['confirmation'])
        self.await_phase(instance, 'connected')
        self.assertEqual(json.loads(process.decisions[0])['expected'][A], saved())
        self.assertTrue(adapter.rows[0]['publishing_authorized'])

    def test_changed_saved_channel_blocks_stale_preview(self):
        instance, adapter, process = self.start(FakeAdapter([]))
        process.preview()
        state = self.await_phase(instance, 'preview')
        adapter.rows.append({**saved(True), 'channel_id': B})
        with self.assertRaises(manager.ManagerError):
            instance.confirm(state['confirmation'])
        self.assertEqual(process.decisions, [])

    def test_cancel_before_or_after_preview_never_saves(self):
        for preview in (False, True):
            instance, adapter, process = self.start()
            if preview:
                process.preview()
                self.await_phase(instance, 'preview')
            instance.cancel()
            self.assertEqual(instance.state()['phase'], 'cancelled')
            self.assertEqual(adapter.rows, [saved()])
            self.assertFalse(process.poll() is None)

    def test_missing_configuration_never_starts_google(self):
        adapter = FakeAdapter(configured=False)
        with self.assertRaises(manager.ManagerError):
            manager.Manager(adapter).begin(False)
        self.assertEqual(adapter.processes, [])

    def test_supervisor_shutdown_stops_pending_worker_and_keeps_saved_grants(self):
        instance, adapter, process = self.start()
        instance.shutdown()
        self.assertIsNotNone(process.poll())
        self.assertEqual(adapter.rows, [saved()])
        self.assertEqual(process.decisions, [])

    def test_second_connection_cannot_start_while_one_is_pending(self):
        instance, adapter, process = self.start()
        with self.assertRaises(manager.ManagerError):
            instance.begin(True)
        self.assertEqual(len(adapter.processes), 1)

    def test_untrusted_authorization_destination_is_rejected(self):
        for url in ('http://accounts.google.com/o/oauth2/v2/auth', 'https://accounts.google.com.evil.example/o/oauth2/v2/auth',
                    'https://user@accounts.google.com/o/oauth2/v2/auth', 'https://accounts.google.com/other'):
            with self.assertRaises(manager.ManagerError):
                manager.google_url(url)

    def test_missing_save_acknowledgment_never_repeats_write(self):
        instance, adapter, process = self.start(FakeAdapter(drop_ack=True))
        process.preview()
        state = self.await_phase(instance, 'preview')
        instance.confirm(state['confirmation'])
        self.await_phase(instance, 'uncertain')
        self.assertEqual(len(process.decisions), 1)
        self.assertEqual(len(adapter.rows), 1)

    def test_http_requires_capability_host_and_post_origin(self):
        origin, key = 'http://127.0.0.1:12345', 'fixture-key'
        headers = {'Host': '127.0.0.1:12345', 'Origin': origin, 'X-Adovo-Key': key}
        self.assertTrue(http.authorized(headers, origin, key, 'POST'))
        for field, value in (('Host', 'attacker.example'), ('Origin', 'http://attacker.example'), ('Origin', 'null'),
                             ('X-Adovo-Key', 'wrong'), ('X-Adovo-Key', '\u00ff')):
            self.assertFalse(http.authorized({**headers, field: value}, origin, key, 'POST'))
        self.assertFalse(http.authorized({k: v for k, v in headers.items() if k != 'Origin'}, origin, key, 'POST'))
        self.assertTrue(http.authorized({k: v for k, v in headers.items() if k != 'Origin'}, origin, key, 'GET'))

    def test_ui_profile_denies_runtime_and_has_only_loopback_network(self):
        profile = manager.ui_profile(Path('/private/tmp/fixture'), Path('/Users/example/connector'))
        self.assertIn('(deny file-read* (subpath "/Users/example/connector"))', profile)
        self.assertNotIn('network-outbound', profile)
        self.assertNotIn('process-fork', profile)
        self.assertNotIn('(subpath "/Users/example")', profile)

    def test_unknown_operations_and_arguments_are_rejected(self):
        instance = manager.Manager(FakeAdapter())
        for operation, arguments in (('shell', {'command': 'anything'}), ('begin', {'publishing': 'yes'}),
                                     ('channels', {'path': 'other'}), ('confirm', {'confirmation': 'old'})):
            with self.assertRaises(manager.ManagerError):
                instance.handle(operation, arguments)


class ConditionalSaveTests(unittest.TestCase):
    def save(self, private, expected, existing=None):
        token = {'scope': ' '.join(yt.PUBLISH_SCOPES), 'refresh_token': 'FAKE_NEW', 'access_token': 'FAKE_ACCESS', 'expires_in': 3600}
        if existing is not None:
            with patch.object(yt, 'PRIVATE', private):
                yt.private_write(yt.connection_path(A), existing)
        decision = json.dumps({'action': 'CONNECT', 'expected': {A: expected}}) + '\n'
        output = io.StringIO()
        with patch.object(yt, 'PRIVATE', private), patch.object(sys, 'stdin', io.StringIO(decision)), redirect_stdout(output):
            yt.confirm_connections({'client_id': 'fake.apps.googleusercontent.com'}, token,
                                   [{'id': A, 'snippet': {'title': 'Fake selected channel'}}], True)
        self.assertNotIn('FAKE_NEW', output.getvalue())
        self.assertNotIn('FAKE_ACCESS', output.getvalue())
        return json.loads((private / (A + '.json')).read_text())

    def test_conditional_new_save_does_not_expose_tokens(self):
        with tempfile.TemporaryDirectory() as temporary:
            private = Path(temporary)
            value = self.save(private, None)
            self.assertEqual(value['refresh_token'], 'FAKE_NEW')
            self.assertEqual(stat.S_IMODE((private / '.channel-save.lock').stat().st_mode), 0o600)

    def test_concurrent_grant_change_is_rejected_before_overwrite(self):
        existing = {'title': 'Fake existing channel', 'authorized_on': 'changed-fixture', 'scopes': list(yt.PUBLISH_SCOPES), 'refresh_token': 'FAKE_KEEP'}
        with tempfile.TemporaryDirectory() as temporary:
            private = Path(temporary)
            with self.assertRaises(yt.SafeError):
                self.save(private, None, existing)
            self.assertEqual(json.loads((private / (A + '.json')).read_text()), existing)

    def test_explicit_upgrade_accepts_only_the_exact_saved_preview(self):
        existing = {'title': 'Fake existing channel', 'authorized_on': 'old-fixture', 'scopes': list(yt.SCOPES), 'refresh_token': 'FAKE_OLD'}
        with tempfile.TemporaryDirectory() as temporary:
            private = Path(temporary)
            value = self.save(private, saved(), existing)
            self.assertEqual(value['refresh_token'], 'FAKE_NEW')
            self.assertIn(yt.PUB.PUBLISH_SCOPE, value['scopes'])


if __name__ == '__main__':
    unittest.main()
