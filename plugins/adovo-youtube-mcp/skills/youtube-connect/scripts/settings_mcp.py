"""Native plugin settings around the existing contained connector and OAuth helpers."""
import importlib.util
import json
from pathlib import Path
import re
import signal
import subprocess
import sys

_spec = importlib.util.spec_from_file_location('native_channel_manager', Path(__file__).with_name('channel_manager.py'))
local = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(local)

CAPABILITY = {'readTool': 'read_channel_settings', 'updateTool': 'update_channel_settings'}
RESOURCE = 'ui://adovo-youtube/channel-manager.html'
APP = 'youtube_channel_manager'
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


class CoreProxy:
    def __init__(self, root):
        self.process = subprocess.Popen([sys.executable, '-I', '-B', str(root / 'launch.py'), 'serve'],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=sys.stderr, text=True, bufsize=1, env=local.CLEAN_ENV)

    def call(self, request):
        self.process.stdin.write(json.dumps(request) + '\n')
        self.process.stdin.flush()
        if 'id' not in request:
            return None
        while True:
            line = self.process.stdout.readline(32 * 1024 * 1024)
            local.require(line and len(line) < 32 * 1024 * 1024, 'The contained connector stopped or exceeded its response limit.')
            response = json.loads(line)
            if response.get('id') == request['id']:
                return response
            local.require('id' not in response, 'Unexpected contained connector response.')
            print(json.dumps(response), flush=True)

    def close(self):
        self.process.stdin.close()
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.terminate()
            self.process.wait(timeout=10)


def dispatch(request, native, core, version):
    local.require(isinstance(request, dict) and request.get('jsonrpc') == '2.0', 'Invalid MCP request.')
    if 'id' not in request:
        return core.call(request)
    method, params = request.get('method'), request.get('params', {})
    local.require(isinstance(params, dict), 'Invalid MCP parameters.')
    value = None
    if method == 'tools/call' and native.handles(params.get('name')):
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
    return response


def run(home, root):
    local.verify_package()
    plugin = local.SCRIPTS.parents[2]
    manifest = plugin / 'plugin.json'
    if not manifest.is_file():
        manifest = plugin / '.codex-plugin/plugin.json'
    version = json.loads(manifest.read_text())['version']
    native = NativeSettings(local.Manager(local.LocalAdapter(home, root)))
    core = CoreProxy(root)
    def stop(signum, frame):
        raise KeyboardInterrupt
    previous = signal.signal(signal.SIGTERM, stop)
    try:
        for line in sys.stdin:
            request = None
            try:
                local.require(len(line) <= 16 * 1024 * 1024, 'MCP request exceeded its limit.')
                request = json.loads(line)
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
