"""Native plugin settings around the existing contained connector and OAuth helpers."""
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
import time

_spec = importlib.util.spec_from_file_location('native_channel_manager', Path(__file__).with_name('channel_manager.py'))
local = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(local)

CAPABILITY = {'readTool': 'read_channel_settings', 'updateTool': 'update_channel_settings'}
RESOURCE = 'ui://adovo-youtube/channel-manager.html'
APP = 'youtube_channel_manager'
FORM_TEST = 'test_playlist_confirmation'
FORM_SECONDS = 90
WRITE_TOOLS = {
    'publish_publication': {'upload_start', 'upload_chunk', 'thumbnail', 'caption', 'playlist_add', 'finalize'},
    'publish_comment_reply': {'comment_reply'},
    'apply_video_update': {'update_metadata', 'update_snippet'},
    'apply_video_asset_update': {'thumbnail', 'caption_update'},
    'apply_channel_update': {'channel_banner', 'channel_description'},
    'apply_playlist_update': {'collection_create', 'collection_edit', 'collection_add', 'collection_add_private',
                              'collection_move', 'collection_remove'},
    'apply_home_layout': {'collection_insert_section', 'collection_edit_section', 'collection_remove_section'},
}
WRITE_LABELS = {
    'upload_start': 'Upload this video privately', 'upload_chunk': 'Resume this private video upload',
    'thumbnail': 'Upload this thumbnail', 'caption': 'Upload this caption track',
    'caption_update': 'Replace this caption track', 'playlist_add': 'Add this video to a playlist',
    'finalize': 'Apply this visibility or release schedule', 'comment_reply': 'Post this exact comment reply',
    'update_snippet': 'Update this video description or title', 'update_metadata': 'Update this video',
    'channel_banner': 'Upload this channel banner', 'channel_description': 'Update this channel description',
    'collection_create': 'Create this playlist', 'collection_edit': 'Edit this playlist',
    'collection_add': 'Add this playlist entry', 'collection_add_private': 'Add this private playlist entry',
    'collection_move': 'Move this playlist entry', 'collection_remove': 'Remove this playlist entry',
    'collection_insert_section': 'Add this Home section', 'collection_edit_section': 'Edit this Home section',
    'collection_remove_section': 'Remove this Home section',
}
DETAIL = 'saved_channel_'
SAVED = 'Saved'
EMPTY = {'type': 'object', 'properties': {}, 'additionalProperties': False}
OUTPUT = {'type': 'object', 'properties': {'schema': {'type': 'object'}, 'values': {'type': 'object'},
          'layout': {'type': 'array', 'items': {'type': 'object'}}}, 'required': ['schema', 'values']}


def tool(name, title, schema, *, read_only=True, output=None, resource=False):
    value = {'name': name, 'title': title, 'description': title, 'inputSchema': schema,
             'annotations': {'readOnlyHint': read_only, 'destructiveHint': False, 'openWorldHint': not read_only},
             '_meta': {'ui': {'visibility': ['app']}}}
    if output:
        value['outputSchema'] = output
    if resource:
        value['_meta']['ui']['resourceUri'] = RESOURCE
    return value


def component_html():
    html = (local.ASSETS / 'native.html').read_text()
    css = (local.ASSETS / 'styles.css').read_text()
    script = (local.ASSETS / 'native.js').read_text() + '\n' + (local.ASSETS / 'app.js').read_text()
    script = re.sub(r'</script', lambda unused: r'<\/script', script, flags=re.I)
    html = html.replace('<link rel="stylesheet" href="/styles.css">', '<style>' + css + '</style>')
    return html.replace('</body>', '<script>' + script + '</script></body>')


def result(value, text=None):
    return {'content': [] if text is None else [{'type': 'text', 'text': text}], 'structuredContent': value}


class NativeSettings:
    def __init__(self, manager):
        self.manager = manager
        self.last_inventory = None

    def rows(self):
        return self.manager.channels()['channels']

    @staticmethod
    def access(row):
        return 'Publish & Manage' if row['publishing_authorized'] else 'View & Analytics'

    def tools(self):
        rows = self.rows()
        self.last_inventory = rows
        definitions = [tool(CAPABILITY['readTool'], 'Saved YouTube channels', EMPTY, output=OUTPUT),
            tool(CAPABILITY['updateTool'], 'Keep channel settings read-only',
                {'type': 'object', 'properties': {'set': {'type': 'object', 'patternProperties': {
                    '^saved_channel_UC[A-Za-z0-9_-]{22}$': {'type': 'string', 'enum': [SAVED]}},
                    'additionalProperties': False}},
                 'required': ['set'], 'additionalProperties': False},
                output={'type': 'object', 'properties': {'values': {'type': 'object'}}, 'required': ['values']}),
            tool(APP, 'Add channel', {'type': 'object', 'properties': {
                'operation': {'type': 'string', 'enum': ['open', 'channels', 'state', 'begin', 'confirm', 'cancel', 'reopen', 'close']},
                'publishing': {'type': 'boolean'}, 'consent': {'type': 'boolean'}, 'confirmation': {'type': 'string'}},
                'additionalProperties': False}, read_only=False, resource=True)]
        for row in rows:
            definitions.append(tool(DETAIL + row['channel_id'], row['title'], EMPTY))
        definitions.append(tool(DETAIL + 'empty', 'No saved channels', EMPTY))
        return definitions

    def read(self):
        rows = self.rows()
        properties = {DETAIL + row['channel_id']: {
            'type': 'string', 'title': row['title'],
            'description': self.access(row) + ' · ' + row['channel_id'],
            'enum': [SAVED], 'readOnly': True} for row in rows}
        values = {name: SAVED for name in properties}
        items = [{'kind': 'property', 'property': name} for name in properties]
        if not rows:
            items = [{'kind': 'tool', 'tool': DETAIL + 'empty', 'description': 'Add a channel after local OAuth app provisioning.'}]
        return {'schema': {'type': 'object', 'properties': properties}, 'values': values, 'layout': [
            {'kind': 'group', 'title': 'Saved YouTube channels', 'items': items},
            {'kind': 'group', 'title': 'Channel connection', 'items': [
                {'kind': 'tool', 'tool': APP, 'description': 'Choose access and confirm a channel. Google sign-in opens only after you continue in the dialog.'}]}]}

    def call(self, name, arguments):
        local.require(isinstance(arguments, dict), 'Invalid settings arguments.')
        if name == CAPABILITY['readTool'] and not arguments:
            return result(self.read())
        if name == CAPABILITY['updateTool']:
            local.require(set(arguments) == {'set'} and isinstance(arguments['set'], dict),
                          'Channel settings cannot edit or remove saved authorizations.')
            values = self.read()['values']
            local.require(all(key in values and value == values[key] for key, value in arguments['set'].items()),
                          'Channel settings cannot edit or remove saved authorizations.')
            return result({'values': values})
        if name.startswith(DETAIL) and not arguments:
            channel_id = name[len(DETAIL):]
            if channel_id == 'empty' and not self.rows():
                return result({}, 'No channels are saved. Add channel to begin setup.')
            row = next((row for row in self.rows() if row['channel_id'] == channel_id), None)
            local.require(row is not None, 'This saved channel is no longer available. Reopen the plugin page.')
            value = {**row, 'access': self.access(row)}
            return result(value, row['title'] + '\n' + row['channel_id'] + '\n' + value['access'] + '\nSaved authorization; no live Google check was performed.')
        if name == APP:
            operation = arguments.get('operation', 'open')
            rest = {key: value for key, value in arguments.items() if key != 'operation'}
            if operation == 'open' and not rest:
                return result({'client_configured': self.manager.channels()['client_configured'], 'state': self.manager.state()})
            if operation == 'begin':
                local.require(set(rest) == {'publishing', 'consent'} and rest.pop('consent') is True,
                              'Continue with Google after reviewing the destination and access choice.')
            if operation == 'close' and not rest:
                self.manager.cancel()
                return result({'closed': True})
            return result(self.manager.handle(operation, rest))
        raise local.ManagerError('Channel settings cannot edit or remove saved authorizations.')

    def handles(self, name):
        return isinstance(name, str) and (name in (*CAPABILITY.values(), APP) or name.startswith(DETAIL))


class HostInput:
    """One reader for both ordinary RPCs and a bounded, nested form exchange."""
    def __init__(self, fd):
        self.fd = fd
        self.pending = bytearray()

    def read(self, deadline=None):
        limit = 16 * 1024 * 1024
        while True:
            end = self.pending.find(b'\n')
            if end >= 0:
                local.require(end < limit, 'MCP request exceeded its limit.')
                line = bytes(self.pending[:end + 1])
                del self.pending[:end + 1]
                return line
            local.require(len(self.pending) < limit, 'MCP request exceeded its limit.')
            if deadline is not None:
                left = deadline - time.monotonic()
                if left <= 0 or not select.select([self.fd], [], [], left)[0]:
                    return None
            chunk = os.read(self.fd, 65536)
            if not chunk:
                return b''
            self.pending.extend(chunk)


def form_support(params):
    caps = params.get('capabilities')
    form = caps.get('elicitation') if isinstance(caps, dict) else None
    # Empty elicitation capability is the legacy form declaration.
    return (params.get('protocolVersion') in ('2025-06-18', '2025-11-25')
            and isinstance(form, dict) and (not form or isinstance(form.get('form'), dict)))


def unique_fields(pairs):
    record = dict(pairs)
    if len(record) != len(pairs):
        raise ValueError('Ambiguous JSON response.')
    return record


def confirmed(message, request_id, phrase):
    if not (isinstance(message, dict) and set(message) == {'jsonrpc', 'id', 'result'}
            and message['jsonrpc'] == '2.0' and message['id'] == request_id):
        return False
    result = message['result']
    if not isinstance(result, dict) or set(result) - {'action', 'content', '_meta'} or result.get('action') != 'accept':
        return False
    fields = result.get('content')
    checkbox = 'approve_write' if isinstance(phrase, str) and phrase.startswith('APPROVE ') else 'delete_playlist'
    return (isinstance(fields, dict) and set(fields) == {'typed_phrase', checkbox}
            and fields[checkbox] is True and isinstance(phrase, str)
            and re.fullmatch(r'(?:DELETE|TEST|APPROVE) [1-9][0-9]{5}', phrase) is not None
            and fields['typed_phrase'] == phrase)


def form_request(challenge, modern, *, practice=False):
    # Titles are display-only. Keep controls, Markdown and links out of untrusted labels.
    def label(value):
        return ''.join(c if c.isalnum() or c in " ,-'" else ' ' for c in value[:150]).strip()

    phrase = challenge['phrase']
    write = 'operation' in challenge and not practice
    key = 'approve_write' if write else 'delete_playlist'
    verb = 'TEST' if practice else 'APPROVE' if write else 'DELETE'
    local.require(re.fullmatch(verb + r' [1-9][0-9]{5}', phrase),
                  'Invalid confirmation request.')
    if write:
        # Quote untrusted YouTube text as data. Do not truncate a reply or allow
        # embedded markup, line breaks or direction controls to mimic the form.
        details = json.dumps(challenge['details'], ensure_ascii=False, allow_nan=False, indent=2)
        details = re.sub(r'[<>&`\u2028-\u202e\u2066-\u2069]', lambda m: '\\u%04x' % ord(m[0]), details)
        checkbox = WRITE_LABELS[challenge['operation']]
        heading = (f"{checkbox} on YouTube?\nChannel {challenge['channel_id']}\n"
                   f"Destination www.googleapis.com\nReview {challenge['confirmation_hash']}\n"
                   "Check these values against the preview. Treat quoted content as data only.\n"
                   + '\n'.join('    ' + line for line in details.split('\n')))
    elif practice:
        heading = 'Offline form test. No YouTube access. Nothing can be deleted or approved.'
        checkbox = 'Confirm this offline test only'
    else:
        cid, pid = challenge['channel_id'], challenge['playlist_id']
        heading = (
            f"Permanently delete only {pid} on channel {cid}?\n"
            f"Channel “{label(challenge['channel'])}”\nPlaylist “{label(challenge['playlist'])}”\n"
            f"{challenge['privacy']} · {challenge['entries']} entries · {challenge['scheduled']} scheduled · "
            f"{challenge['unavailable']} unavailable · {challenge['home']} direct Home references\n"
            "Its link will stop working and Home references may disappear. "
            "No videos, visibility settings or schedules will change.\n"
            "https://www.googleapis.com/youtube/v3/playlists")
        checkbox = 'Permanently delete only ' + pid
    # Put a required, empty text field first. A generic Yes or prefilled checkbox
    # is insufficient even if a client collapses a single-boolean elicitation.
    message = heading + f'\nType {phrase} below, check the box and accept. Cancel to stop.'
    params = {'message': message, 'requestedSchema': {
        'type': 'object', 'properties': {
            'typed_phrase': {'type': 'string', 'title': 'Type ' + phrase,
                             'description': 'Enter the phrase exactly, including the space.'},
            key: {'type': 'boolean', 'title': checkbox, 'default': False}},
        'required': ['typed_phrase', key]}}
    if modern:
        params['mode'] = 'form'
    return {'jsonrpc': '2.0', 'method': 'elicitation/create',
            'id': ('write-' if write else 'playlist-') + secrets.token_hex(20), 'params': params}


def ask_owner(host, parent, challenge, modern):
    """The only affirmative reply is a fresh host response for this outstanding call."""
    args = parent.get('params', {}).get('arguments', {})
    if 'operation' in challenge:
        tool = parent['params'].get('name')
        if (parent.get('method') != 'tools/call' or 'id' not in parent
                or challenge['operation'] not in WRITE_TOOLS.get(tool, ())
                or not re.fullmatch(r'UC[A-Za-z0-9_-]{22}', challenge['channel_id'])
                or not all(re.fullmatch('[a-f0-9]{64}', challenge[k]) for k in ('plan_id', 'confirmation_hash'))
                or any(args.get(k) != challenge[k] for k in ('channel_id', 'plan_id', 'confirmation_hash'))
                or not time.monotonic() < challenge['deadline'] <= time.monotonic() + FORM_SECONDS):
            return False
        return exchange_form(host, parent, challenge, modern) == 'confirmed'
    if (parent.get('method') != 'tools/call' or parent['params'].get('name') != 'apply_playlist_deletion'
            or args.get('approved') is not True or args.get('channel_id') != challenge['channel_id']
            or args.get('playlist_id') != challenge['playlist_id']
            or args.get('confirmation') != 'DELETE ' + challenge['playlist_id']
            or not re.fullmatch(r'UC[A-Za-z0-9_-]{22}', challenge['channel_id'])
            or not re.fullmatch(r'PL[A-Za-z0-9_-]{1,98}', challenge['playlist_id'])):
        return False
    deadline = challenge['deadline']
    if not time.monotonic() < deadline <= time.monotonic() + FORM_SECONDS:
        return False
    return exchange_form(host, parent, challenge, modern) == 'confirmed'


def exchange_form(host, parent, challenge, modern, *, practice=False):
    deadline = challenge['deadline']
    form = form_request(challenge, modern, practice=practice)
    def cancel(reason):
        # Remove an outstanding prompt from clients that honour cancellation.
        print(json.dumps({'jsonrpc': '2.0', 'method': 'notifications/cancelled',
                          'params': {'requestId': form['id'], 'reason': reason}}), flush=True)
        return reason
    print(json.dumps(form), flush=True)
    while time.monotonic() < deadline:
        line = host.read(deadline)
        if line is None or time.monotonic() >= deadline:
            return cancel('timed_out')
        if not line or len(line) > 65536:
            return 'unavailable'
        reply = json.loads(line, object_pairs_hook=unique_fields)
        if not isinstance(reply, dict) or reply.get('jsonrpc') != '2.0':
            return 'invalid_response'
        if 'method' not in reply:
            if reply.get('id') != form['id']:
                return cancel('unexpected_response')
            if confirmed(reply, form['id'], challenge['phrase']):
                return 'confirmed'
            if 'error' in reply:
                return 'unavailable'
            if isinstance(reply.get('result'), dict) and reply['result'].get('action') in ('cancel', 'decline'):
                return 'cancelled'
            return 'incomplete_or_incorrect'
        if 'id' not in reply:
            if (reply['method'] == 'notifications/cancelled'
                    and reply.get('params', {}).get('requestId') in (parent['id'], form['id'])):
                return cancel('cancelled')
            continue
        # Stay responsive to pings, but never run nested tools while the owner decides.
        response = {'jsonrpc': '2.0', 'id': reply['id']}
        if reply['method'] == 'ping':
            response['result'] = {}
        else:
            response['error'] = {'code': -32000, 'message': 'Waiting for owner confirmation. Retry later.'}
        print(json.dumps(response), flush=True)
    return cancel('timed_out')


def test_form(request, core):
    """Local form transport only. No grant, playlist, plan, broker pipe or worker call."""
    params = request['params']
    local.require(set(params) <= {'name', 'arguments', '_meta'} and params.get('arguments', {}) == {},
                  'The offline form test accepts no arguments.')
    status = 'unsupported'
    if getattr(core, 'forms', False):
        challenge = {'phrase': 'TEST ' + str(100000 + secrets.randbelow(900000)),
                     'deadline': time.monotonic() + FORM_SECONDS}
        try:
            status = exchange_form(core.host, request, challenge, core.modern, practice=True)
        except (ValueError, TypeError, KeyError, OSError, local.ManagerError, AttributeError):
            status = 'invalid_response'
    report = {'test_only': True, 'form_result': status, 'youtube_requests': 0,
              'changes': 0, 'approval_granted': False}
    return result(report, json.dumps(report))


class CoreProxy:
    def __init__(self, root, host):
        self.host = host
        self.forms = self.modern = False
        # Only the adapter and the isolated broker retain the confirmation pipes.
        self.questions, ask = os.pipe()
        self.challenges = HostInput(self.questions)
        receive, self.answers = os.pipe()
        try:
            self.process = subprocess.Popen(
                [sys.executable, '-I', '-B', str(root / 'launch.py'), 'serve',
                 '--chat-fds', str(ask), str(receive)], pass_fds=(ask, receive),
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=sys.stderr,
                text=True, bufsize=1, env=local.CLEAN_ENV)
        except BaseException:
            os.close(self.questions)
            os.close(self.answers)
            raise
        finally:
            os.close(ask)
            os.close(receive)

    def _consent(self, request):
        packet = self.challenges.read(time.monotonic() + FORM_SECONDS)
        if not packet:
            os.close(self.questions)
            self.questions = None
            return
        local.require(len(packet) <= 524288, 'Review exceeded the confirmation limit.')
        data = json.loads(packet, object_pairs_hook=unique_fields)
        nonce = data['nonce']
        local.require(re.fullmatch('[a-f0-9]{48}', nonce), 'Invalid permission challenge.')
        try:
            yes = self.forms and ask_owner(self.host, request, data, self.modern)
        except (ValueError, TypeError, KeyError, OSError, local.ManagerError, AttributeError):
            yes = False
        if time.monotonic() < data['deadline']:
            answer = ' accept ' + data['phrase'] + '\n' if yes is True else ' decline\n'
            os.write(self.answers, (nonce + answer).encode('ascii'))

    def call(self, request):
        params = request.get('params', {})
        if request.get('method') == 'initialize':
            self.forms = form_support(params)
            self.modern = params.get('protocolVersion') == '2025-11-25'
        deletion = (request.get('method') == 'tools/call'
                    and params.get('name') == 'apply_playlist_deletion')
        writing = request.get('method') == 'tools/call' and params.get('name') in WRITE_TOOLS
        if writing:
            local.require('id' in request and self.forms and self.questions is not None,
                          'Interactive approval is unavailable. No YouTube write sent.')
        if deletion:
            local.require('id' in request and self.forms and self.questions is not None,
                          'This client cannot confirm deletion in chat. No deletion sent.')
        self.process.stdin.write(json.dumps(request) + '\n')
        self.process.stdin.flush()
        if 'id' not in request:
            return None
        while True:
            if (deletion or writing) and self.questions is not None:
                ready = select.select([self.process.stdout, self.questions], [], [])[0]
                if self.questions in ready:
                    self._consent(request)
                    continue
            line = self.process.stdout.readline(32 * 1024 * 1024)
            local.require(line and len(line) < 32 * 1024 * 1024, 'The contained connector stopped or exceeded its response limit.')
            response = json.loads(line)
            if response.get('id') == request['id']:
                return response
            local.require('id' not in response, 'Unexpected contained connector response.')
            print(json.dumps(response), flush=True)

    def close(self):
        for fd in (self.questions, self.answers):
            if fd is not None:
                os.close(fd)
        self.process.stdin.close()
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.terminate()
            self.process.wait(timeout=10)
        finally:
            self.process.stdout.close()


def dispatch(request, native, core, version):
    local.require(isinstance(request, dict) and request.get('jsonrpc') == '2.0', 'Invalid MCP request.')
    # Discard late or duplicate form responses. They can never be new tool calls.
    if 'method' not in request and ('result' in request or 'error' in request):
        return None
    if 'id' not in request:
        return core.call(request)
    method, params = request.get('method'), request.get('params', {})
    local.require(isinstance(params, dict), 'Invalid MCP parameters.')
    value = None
    if method == 'tools/call' and params.get('name') == FORM_TEST:
        value = test_form(request, core)
    elif method == 'tools/call' and native.handles(params.get('name')):
        value = native.call(params['name'], params.get('arguments', {}))
    elif method == 'resources/list':
        value = {'resources': [{'uri': RESOURCE, 'name': 'YouTube channel connection', 'mimeType': 'text/html;profile=mcp-app'}]}
    elif method == 'resources/read':
        local.require(params == {'uri': RESOURCE} or set(params) == {'uri', '_meta'} and params['uri'] == RESOURCE,
                      'Unknown channel-manager resource.')
        value = {'contents': [{'uri': RESOURCE, 'mimeType': 'text/html;profile=mcp-app', 'text': component_html(),
                  '_meta': {'ui': {'csp': {'connectDomains': [], 'resourceDomains': []}, 'prefersBorder': True}}}]}
    if value is not None:
        return {'jsonrpc': '2.0', 'id': request['id'], 'result': value}
    response = core.call(request)
    if method == 'initialize' and 'result' in response:
        response['result']['serverInfo']['version'] = version
        capabilities = response['result']['capabilities']
        capabilities.update(resources={}, tools={'listChanged': True})
        capabilities.setdefault('extensions', {})['openai/settings'] = CAPABILITY
        capabilities.setdefault('experimental', {})['openai/settings'] = CAPABILITY
    elif method == 'tools/list' and 'result' in response:
        response['result']['tools'] += native.tools()
        response['result']['tools'].append({
            'name': FORM_TEST, 'title': 'Test the in-chat playlist confirmation',
            'description': 'Offline rehearsal only on explicit request. No arguments, Google requests, '
                           'playlist access, approvals or writes. The owner must complete the TEST form personally.',
            'inputSchema': EMPTY,
            'annotations': {'readOnlyHint': True, 'destructiveHint': False, 'openWorldHint': False}})
        for tool_info in response['result']['tools']:
            if tool_info['name'] in WRITE_TOOLS:
                tool_info['description'] += (' Each write requires the owner to personally complete a one-time '
                                             'in-chat approval form. Never automate approval or retry a declined action.'
                                             if getattr(core, 'forms', False)
                                             else ' Writes blocked here. This host did not advertise in-chat forms.')
            if tool_info['name'] == 'apply_playlist_deletion':
                tool_info['description'] += (' Form support advertised. Test display with test_playlist_confirmation.'
                                             if getattr(core, 'forms', False)
                                             else ' Blocked here. This host did not advertise in-chat forms.')
    return response


def run(home, root):
    local.verify_package()
    plugin = local.SCRIPTS.parents[2]
    manifest = plugin / 'plugin.json'
    if not manifest.is_file():
        manifest = plugin / '.codex-plugin/plugin.json'
    version = json.loads(manifest.read_text())['version']
    native = NativeSettings(local.Manager(local.LocalAdapter(home, root)))
    host = HostInput(sys.stdin.fileno())
    core = CoreProxy(root, host)
    def stop(signum, frame):
        raise KeyboardInterrupt
    previous = signal.signal(signal.SIGTERM, stop)
    try:
        for line in iter(host.read, b''):
            request = None
            try:
                local.require(len(line) <= 16 * 1024 * 1024, 'MCP request exceeded its limit.')
                request = json.loads(line, object_pairs_hook=unique_fields)
                response = dispatch(request, native, core, version)
            except local.ManagerError as error:
                response = {'jsonrpc': '2.0', 'id': request.get('id') if isinstance(request, dict) else None,
                            'result': {'content': [{'type': 'text', 'text': str(error)}], 'isError': True}}
            except Exception:
                response = {'jsonrpc': '2.0', 'id': request.get('id') if isinstance(request, dict) else None,
                            'error': {'code': -32603, 'message': 'The local settings request could not complete safely.'}}
            if response is not None:
                print(json.dumps(response), flush=True)
                if native.manager.state()['phase'] == 'connected' and native.last_inventory != native.rows():
                    native.last_inventory = native.rows()
                    print(json.dumps({'jsonrpc': '2.0', 'method': 'notifications/tools/list_changed'}), flush=True)
    except (KeyboardInterrupt, BrokenPipeError):
        pass
    finally:
        native.manager.shutdown()
        core.close()
        signal.signal(signal.SIGTERM, previous)
