"""Native settings protocol with fake channel grants and a contained-core stub."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import unittest

SKILL=Path(__file__).resolve().parents[1]
def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
native=load('native_settings_fixture',SKILL/'scripts/settings_mcp.py')
fixtures=load('native_manager_fixture',SKILL/'tests/test_channel_manager.py')


class Core:
    def __init__(self):
        self.calls=[]
    def call(self,request):
        self.calls.append(deepcopy(request))
        method=request['method']
        if 'id' not in request:
            return None
        if method=='initialize':
            value={'protocolVersion':'2025-06-18','serverInfo':{'name':'youtube_local','version':'1.6.0'},'capabilities':{'tools':{}}}
        elif method=='tools/list':
            value={'tools':[{'name':'list_connections','inputSchema':native.EMPTY}]}
        else:
            value={'content':[{'type':'text','text':'fake core response'}]}
        return {'jsonrpc':'2.0','id':request['id'],'result':value}


class ChatConfirmationTests(unittest.TestCase):
    def test_late_replies_never_reach_worker(self):
        core = Core()
        for field in ('result', 'error'):
            message = {'jsonrpc': '2.0', 'id': 'playlist-old', field: {'action': 'accept'}}
            self.assertIsNone(native.dispatch(message, None, core, 'fixture'))
        self.assertEqual(core.calls, [])

    def test_only_supported_mcp_form_capabilities_enable_deletion(self):
        for version in ('2025-11-25', '2025-06-18'):
            for mode in ({}, {'form': {}}, {'form': {}, 'url': {}}):
                self.assertTrue(native.form_support({'protocolVersion': version, 'capabilities': {'elicitation': mode}}))
        for mode in (None, True, {'url': {}}, {'form': False}):
            self.assertFalse(native.form_support({'protocolVersion': '2025-11-25', 'capabilities': {'elicitation': mode}}))
        self.assertFalse(native.form_support({'protocolVersion': '2025-03-26', 'capabilities': {'elicitation': {}}}))
        core = native.CoreProxy.__new__(native.CoreProxy)
        core.forms = False
        with self.assertRaisesRegex(native.local.ManagerError, 'cannot confirm'):
            core.call({'id': 1, 'method': 'tools/call', 'params': {'name': 'apply_playlist_deletion'}})

    def test_response_requires_a_fresh_exact_positive_checkbox(self):
        phrase = 'DELETE 123456'
        def reply(value, index='a'):
            return {'jsonrpc': '2.0', 'id': index,
                    'result': {'action': 'accept', 'content': {'delete_playlist': value, 'typed_phrase': phrase}}}
        self.assertTrue(native.confirmed(reply(True), 'a', phrase))
        for invalid in (1, 'true', None, False, ['yes'], {'approved': True}):
            self.assertFalse(native.confirmed(reply(invalid), 'a', phrase))
        self.assertFalse(native.confirmed(reply(True, 'earlier'), 'a', phrase))
        self.assertFalse(native.confirmed(dict(reply(True), error={}), 'a', phrase))
        legacy = reply(True)
        legacy['result']['content'].pop('typed_phrase')
        legacy['result']['_meta'] = None
        self.assertFalse(native.confirmed(legacy, 'a', phrase))
        for invalid in ('TEST 123456', 'DELETE 123457', 'delete 123456', '', 123456, None, phrase + ' '):
            bad = reply(True)
            bad['result']['content']['typed_phrase'] = invalid
            self.assertFalse(native.confirmed(bad, 'a', phrase))
        for state in ('decline', 'cancel', 'timeout'):
            data = reply(True)
            data['result']['action'] = state
            self.assertFalse(native.confirmed(data, 'a', phrase))
        with self.assertRaises(ValueError):
            json.loads('{"delete_playlist": false, "delete_playlist": true}', object_pairs_hook=native.unique_fields)

    def test_cancellation_ping_timeout_and_wrong_target(self):
        import os, time
        from unittest.mock import patch
        data = {'channel_id': 'UC' + 'x'*22, 'playlist_id': 'PLfictional', 'privacy': 'private',
                'channel': 'Fixture', 'playlist': 'Test', 'entries': 0, 'home': 0, 'scheduled': 0,
                'unavailable': 0, 'deadline': time.monotonic()+2, 'phrase': 'DELETE 345678'}
        args = dict(channel_id=data['channel_id'], playlist_id=data['playlist_id'], approved=True,
                    confirmation='DELETE PLfictional')
        parent = {'method': 'tools/call', 'id': 77,
                  'params': {'name': 'apply_playlist_deletion', 'arguments': args}}
        rd, wr = os.pipe()
        try:
            host = native.HostInput(rd)
            self.assertIsNone(host.read(time.monotonic()+0.01))
            os.write(wr, b'{"jsonrpc":"2.0","id":11,"method":"ping"}\n'
                         b'{"jsonrpc":"2.0","method":"notifications/cancelled","params":{"requestId":77}}\n')
            with patch.object(native, 'print', create=True) as sent:
                self.assertFalse(native.ask_owner(host, parent, data, False))
                self.assertEqual(sent.call_count, 3)
                self.assertNotIn('mode', json.loads(sent.call_args_list[0].args[0])['params'])
                self.assertEqual(json.loads(sent.call_args_list[1].args[0])['id'], 11)
                self.assertEqual(json.loads(sent.call_args_list[2].args[0])['method'], 'notifications/cancelled')
                sent.reset_mock()
                for change in ({'playlist_id':'PLwrong'}, {'channel_id':'UC'+'a'*22}, {'deadline': 0},
                               {'deadline': time.monotonic() + native.FORM_SECONDS + 5}):
                    self.assertFalse(native.ask_owner(host, parent, dict(data, **change), True))
                sent.assert_not_called()
        finally:
            os.close(rd)
            os.close(wr)

    def test_probe_cannot_accept_arguments_or_reach_the_worker(self):
        core = Core()
        req = {'jsonrpc': '2.0', 'method': 'tools/call', 'id': 3, 'params': {'name': native.FORM_TEST}}
        response = native.dispatch(req, None, core, 'fixture')['result']['structuredContent']
        self.assertEqual(response['form_result'], 'unsupported')
        for bad in ({'approved': True}, {'channel_id': fixtures.A}, {'typed_phrase': 'DELETE 456789'},
                    {'playlist_id': 'PLdemo'}, {'plan_id': 'a'*64}, None):
            req['params']['arguments'] = bad
            with self.assertRaises(native.local.ManagerError):
                native.dispatch(req, None, core, 'fixture')
        self.assertFalse(core.calls)

    def test_expiry_cancels_the_form_and_discards_late_replies(self):
        from unittest.mock import Mock, patch
        core = Core()
        core.host, core.forms, core.modern = Mock(), True, True
        core.host.read.return_value = None
        req = {'jsonrpc': '2.0', 'method': 'tools/call', 'id': 4, 'params': {'name': native.FORM_TEST}}
        with patch.object(native, 'print', create=True) as sent:
            result = native.dispatch(req, None, core, 'fixture')['result']['structuredContent']
        self.assertEqual(result['form_result'], 'timed_out')
        first, last = [json.loads(item.args[0]) for item in sent.call_args_list]
        self.assertEqual(last['method'], 'notifications/cancelled')
        self.assertEqual(last['params']['requestId'], first['id'])
        late = {'jsonrpc':'2.0', 'id':first['id'], 'result':{'action':'accept', 'content': {
            'delete_playlist':True, 'typed_phrase':first['params']['requestedSchema']['properties']['typed_phrase']['title'][5:]}}}
        self.assertIsNone(native.dispatch(late, None, core, 'fixture'))
        self.assertFalse(core.calls)

    def test_offline_form_round_trip_over_real_standard_io(self):
        import subprocess, sys, select
        # The child has only a stub with an input stream. There is no worker or broker.
        with subprocess.Popen([sys.executable, '-I', '-B', str(Path(__file__).resolve()), '--form-only'],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              bufsize=0) as proc:
            def send(obj):
                proc.stdin.write((json.dumps(obj) + '\n').encode())
            def receive():
                self.assertTrue(select.select([proc.stdout], [], [], 5)[0], 'Form exchange stalled')
                return json.loads(proc.stdout.readline())
            ids = set()
            try:
                for n, test in enumerate(('boolean_only', 'wrong', 'cancel', 'decline', 'unchecked', 'valid')):
                    send({'jsonrpc': '2.0', 'method': 'tools/call', 'id': n,
                          'params': {'name': native.FORM_TEST, 'arguments': {}}})
                    form = receive()
                    self.assertEqual(form['method'], 'elicitation/create')
                    self.assertNotIn(form['id'], ids)
                    ids.add(form['id'])
                    self.assertEqual(form['params']['mode'], 'form')
                    self.assertNotIn('DELETE', json.dumps(form))
                    schema = form['params']['requestedSchema']
                    self.assertEqual(schema['required'], ['typed_phrase', 'delete_playlist'])
                    field = schema['properties']['typed_phrase']
                    self.assertNotIn('default', field)
                    phrase = field['title'][5:]
                    self.assertRegex(phrase, '^TEST [1-9][0-9]{5}$')
                    self.assertIn(phrase, form['params']['message'])
                    self.assertFalse(schema['properties']['delete_playlist']['default'])
                    content = {'delete_playlist': test != 'unchecked'}
                    if test != 'boolean_only':
                        content['typed_phrase'] = phrase if test != 'wrong' else phrase + '!'
                    action = test if test in ('cancel', 'decline') else 'accept'
                    send({'jsonrpc': '2.0', 'id': form['id'],
                          'result': {'action': action, 'content': content, '_meta': None}})
                    result = receive()
                    self.assertEqual(result['id'], n)
                    report = result['result']['structuredContent']
                    self.assertEqual(report['form_result'], 'confirmed' if test == 'valid' else
                                     'cancelled' if test in ('cancel', 'decline') else 'incomplete_or_incorrect')
                    self.assertTrue(report['test_only'])
                    self.assertFalse(report['approval_granted'])
                    self.assertEqual((report['youtube_requests'], report['changes']), (0, 0))
                    self.assertNotIn(phrase, json.dumps(result))
                proc.stdin.close()
                self.assertEqual(proc.wait(timeout=5), 0)
                self.assertFalse(proc.stderr.read())
            finally:
                if proc.poll() is None:
                    proc.kill()


class NativeSettingsTests(unittest.TestCase):
    def setUp(self):
        self.adapter=fixtures.FakeAdapter([fixtures.saved(True)])
        self.manager=fixtures.manager.Manager(self.adapter)
        self.native=native.NativeSettings(self.manager)
        self.core=Core()
        self.addCleanup(self.manager.shutdown)
    def rpc(self,method,params=None):
        return native.dispatch({'jsonrpc':'2.0','id':1,'method':method,'params':params or {}},self.native,self.core,'1.6.1')['result']

    def test_initialize_advertises_native_settings_with_legacy_compatibility(self):
        value=self.rpc('initialize',{'protocolVersion':'2025-06-18'})
        self.assertEqual(value['capabilities']['extensions']['openai/settings'],native.CAPABILITY)
        self.assertEqual(value['capabilities']['experimental']['openai/settings'],native.CAPABILITY)
        self.assertEqual(value['serverInfo']['version'],'1.6.1')
        self.assertEqual(self.adapter.processes,[])

    def test_settings_list_uses_live_names_fixed_status_and_add_button(self):
        value=self.native.call(native.CAPABILITY['readTool'],{})['structuredContent']
        definitions={entry['name']:entry for entry in self.native.tools()}
        first=value['layout'][0]['items'][0]
        self.assertEqual(first['kind'],'property')
        field=value['schema']['properties'][first['property']]
        self.assertIn('Publish & Manage',field['description'])
        self.assertEqual(field['title'],'Fake existing channel')
        self.assertEqual(field['enum'],['Saved'])
        self.assertTrue(field['readOnly'])
        self.assertEqual(value['values'][first['property']],'Saved')
        self.assertEqual(value['layout'][1]['items'][0]['tool'],native.APP)
        self.assertEqual(definitions[native.APP]['title'],'Add channel')
        self.assertEqual(self.adapter.processes,[])

    def test_added_channel_label_does_not_depend_on_cached_tool_inventory(self):
        cached={entry['name']:entry for entry in self.native.tools()}
        channel_id='UC-'+'b'*21
        self.adapter.rows.append({'channel_id':channel_id,'title':'New channel — 新',
                                 'authorized_on':'new-fixture','publishing_authorized':True})
        value=self.native.read()
        item=value['layout'][0]['items'][-1]
        self.assertNotIn(item['property'],cached)
        field=value['schema']['properties'][item['property']]
        self.assertEqual(field['title'],'New channel — 新')
        self.assertIn(channel_id,field['description'])
        self.assertNotIn('tool',item)
        self.assertEqual(self.adapter.processes,[])

    def test_renamed_channel_uses_fresh_title_in_settings_schema(self):
        cached=self.native.tools()
        self.adapter.rows[0]['title']='Updated name <untrusted>'
        value=self.native.read()
        self.assertEqual(value['schema']['properties'][native.DETAIL+fixtures.A]['title'],'Updated name <untrusted>')
        self.assertEqual(next(row for row in cached if row['name']==native.DETAIL+fixtures.A)['title'],'Fake existing channel')

    def test_only_the_current_saved_status_can_be_echoed_without_mutation(self):
        before=deepcopy(self.adapter.rows)
        key=native.DETAIL+fixtures.A
        self.assertEqual(self.native.call(native.CAPABILITY['updateTool'],{'set':{key:'Saved'}})['structuredContent'],
                         {'values':{key:'Saved'}})
        for update in ({key:'Disconnected'},{key:False},{native.DETAIL+fixtures.B:'Saved'},
                       {key:'Saved','refresh_token':'FAKE'}):
            with self.assertRaises(native.local.ManagerError):
                self.native.call(native.CAPABILITY['updateTool'],{'set':update})
        self.assertEqual(self.adapter.rows,before)
        self.assertEqual(self.adapter.processes,[])

    def test_empty_configuration_still_exposes_safe_native_setup(self):
        self.adapter.rows=[]
        self.adapter.configured=False
        value=self.native.read()
        tool=value['layout'][0]['items'][0]['tool']
        self.assertIn(tool,{item['name'] for item in self.native.tools()})
        self.assertFalse(self.native.call(native.APP,{})['structuredContent']['client_configured'])
        self.assertEqual(self.adapter.processes,[])

    def test_native_tools_are_app_only_and_read_tool_has_output_schema(self):
        for definition in self.native.tools():
            self.assertEqual(definition['_meta']['ui']['visibility'],['app'])
        definition=next(row for row in self.native.tools() if row['name']==native.CAPABILITY['readTool'])
        self.assertEqual(definition['outputSchema'],native.OUTPUT)

    def test_ordinary_tools_are_forwarded_without_altering_arguments(self):
        params={'name':'get_video_details','arguments':{'channel_id':fixtures.A,'video_id':'fake'}}
        self.rpc('tools/call',params)
        self.assertEqual(self.core.calls[0]['params'],params)

    def test_tools_list_preserves_existing_core_and_adds_native_actions(self):
        value=self.rpc('tools/list')
        self.assertEqual(value['tools'][0]['name'],'list_connections')
        self.assertIn(native.APP,{row['name'] for row in value['tools']})
        probe = next(row for row in value['tools'] if row['name'] == native.FORM_TEST)
        self.assertEqual(probe['inputSchema'], native.EMPTY)
        self.assertEqual(probe['annotations'], {'readOnlyHint': True, 'destructiveHint': False, 'openWorldHint': False})

    def test_connection_settings_cannot_mutate_grants(self):
        self.assertEqual(self.native.call(native.CAPABILITY['updateTool'],{'set':{}})['structuredContent'],
                         {'values':{native.DETAIL+fixtures.A:'Saved'}})
        for arguments in ({'set':{'publishing':False}},{'set':{'refresh_token':'FAKE'}},{'remove':fixtures.A}):
            with self.assertRaises(native.local.ManagerError):
                self.native.call(native.CAPABILITY['updateTool'],arguments)
        self.assertEqual(self.adapter.rows,[fixtures.saved(True)])

    def test_details_return_only_selected_saved_identity_without_google(self):
        result=self.native.call(native.DETAIL+fixtures.A,{})
        self.assertIn(fixtures.A,result['content'][0]['text'])
        self.assertNotIn('refresh_token',json.dumps(result))
        with self.assertRaises(native.local.ManagerError):
            self.native.call(native.DETAIL+fixtures.B,{})
        self.assertEqual(self.adapter.processes,[])

    def test_open_resource_and_read_state_never_begin_oauth(self):
        self.native.call(native.APP,{})
        self.native.call(native.APP,{'operation':'channels'})
        self.native.call(native.APP,{'operation':'state'})
        resource=self.rpc('resources/read',{'uri':native.RESOURCE})['contents'][0]
        self.assertEqual(resource['mimeType'],'text/html;profile=mcp-app')
        self.assertIn('globalThis.AdovoNative',resource['text'])
        self.assertNotIn('src="/app.js"',resource['text'])
        self.assertNotIn('<dialog',resource['text'])
        self.assertNotIn('id="channels"',resource['text'])
        self.assertNotIn('id="refresh"',resource['text'])
        self.assertEqual(set(self.native.call(native.APP,{})['structuredContent']),{'client_configured','state'})
        self.assertEqual(resource['_meta']['ui']['csp'],{'connectDomains':[],'resourceDomains':[]})
        self.assertEqual(self.adapter.processes,[])

    def test_unknown_resources_are_rejected(self):
        for uri in ('file:///private/token','https://invalid.example','ui://other/resource'):
            with self.assertRaises(native.local.ManagerError):
                self.rpc('resources/read',{'uri':uri})

    def test_begin_requires_explicit_continue_and_valid_access(self):
        for arguments in ({'operation':'begin','publishing':True},{'operation':'begin','publishing':True,'consent':False},
                          {'operation':'begin','publishing':'true','consent':True}):
            with self.assertRaises((native.local.ManagerError,fixtures.manager.ManagerError)):
                self.native.call(native.APP,arguments)
        self.assertEqual(self.adapter.processes,[])

    def test_add_confirm_and_close_reuse_existing_manager_guards(self):
        self.native.call(native.APP,{'operation':'begin','publishing':True,'consent':True})
        fixtures.ManagerTests().await_phase(self.manager,'authorizing')
        process=self.adapter.processes[-1]
        process.preview()
        state=fixtures.ManagerTests().await_phase(self.manager,'preview')
        self.native.call(native.APP,{'operation':'confirm','confirmation':state['confirmation']})
        fixtures.ManagerTests().await_phase(self.manager,'connected')
        self.assertEqual(self.adapter.rows[0],fixtures.saved(True))
        self.assertEqual(len(process.decisions),1)
        self.assertTrue(self.native.call(native.APP,{'operation':'close'})['structuredContent']['closed'])
        self.assertEqual(len(self.native.read()['layout'][0]['items']),2)


def fictional_core():
    """Test subprocess. Real stdio framing with synthetic grants and an in-memory provider."""
    import sys
    fake = load('approval_collection_fixtures', SKILL/'tests/test_collections.py')
    fixture = fake.Collections()
    fixture.setUp()
    try:
        fixture.g.seed(privacy='private')
        fake.col.CHAT_FDS = tuple(map(int, sys.argv[2:]))
        fake.yt.serve(fixture.yt)
    finally:
        fixture.doCleanups()


class ChatTransportTests(unittest.TestCase):
    def test_stdio_adapter_preview_user_choice_and_receipt(self):
        import os, sys, subprocess
        from unittest.mock import patch
        start = subprocess.Popen
        def fixture_process(argv, **kwargs):
            self.assertEqual(argv[-3], '--chat-fds')
            self.assertEqual(tuple(map(int, argv[-2:])), kwargs['pass_fds'])
            return start([sys.executable, '-I', '-B', str(Path(__file__).resolve()),
                          '--fictional-core', *argv[-2:]], **kwargs)
        read, write = os.pipe()
        self.addCleanup(os.close, read)
        self.addCleanup(os.close, write)
        with patch.object(native.subprocess, 'Popen', side_effect=fixture_process):
            proxy = native.CoreProxy(SKILL, native.HostInput(read))
        self.addCleanup(proxy.close)
        def rpc(index, method, **params):
            request = {'jsonrpc': '2.0', 'id': index, 'method': method, 'params': params}
            reply = proxy.call(request)
            self.assertEqual(reply['id'], index)
            return reply['result']
        def call(index, name, **args):
            result = rpc(index, 'tools/call', name=name, arguments=args)
            self.assertFalse(result.get('isError'), result)
            return json.loads(result['content'][0]['text'])
        rpc(1, 'initialize', protocolVersion='2025-11-25', capabilities={'elicitation': {'form': {}}})
        target = dict(channel_id='UC'+'a'*22, playlist_id='PLdemo')
        choices = []
        def client(data, flush):
            form = json.loads(data)
            self.assertEqual(form['method'], 'elicitation/create')
            self.assertIn('PLdemo', form['params']['message'])
            self.assertTrue(flush)
            choices.append(form['id'])
            phrase = form['params']['requestedSchema']['properties']['typed_phrase']['title'][5:]
            answer = {'jsonrpc': '2.0', 'id': form['id'],
                      'result': {'action': 'accept', 'content': {'delete_playlist': True, 'typed_phrase': phrase}}}
            os.write(write, (json.dumps(answer) + '\n').encode())
        with patch.object(native, 'print', create=True, side_effect=client):
            p = call(2, 'prepare_playlist_deletion', **target)
            self.assertEqual(p['phase'], 'awaiting_approval')
            self.assertEqual(choices, [])
            args = dict(**target, confirmation=p['confirmation'], confirmation_hash=p['confirmation_hash'],
                        approved=True, plan_id=p['plan_id'])
            receipt = call(3, 'apply_playlist_deletion', **args)
            self.assertEqual(receipt['phase'], 'verified')
            self.assertEqual(receipt['video_writes'], 0)
            self.assertEqual(call(4, 'get_playlist_deletion_status', **target, plan_id=p['plan_id']), receipt)
            self.assertEqual(call(5, 'apply_playlist_deletion', **args), receipt)
            self.assertEqual(len(choices), 1)
            self.assertIn('tools', rpc(6, 'tools/list'))


class WriteApprovalTests(unittest.TestCase):
    """Synthetic data and private test pipes only. No client, grant or network."""
    def setUp(self):
        self.broker = load('fake_write_transport', SKILL/'assets/connector/google_broker.py')
        self.context = dict(channel_id='UC' + 'a'*22, plan_id='c'*64, confirmation_hash='b'*64)
        self.args = dict(channel_id=self.context['channel_id'], video_id='video123456',
                         thread_id='thread', parent_comment_id='parent', context_hash='d'*64,
                         reply_text='Thank you for watching!')
        self.parent = dict(jsonrpc='2.0', id=11, method='tools/call',
                           params=dict(name='publish_comment_reply', arguments=self.context))

    def test_all_mutations_blocked_without_a_form_even_via_raw_broker(self):
        from unittest.mock import patch
        gate = self.broker.WriteGate(())
        operations = set().union(*native.WRITE_TOOLS.values())
        self.assertEqual(operations, set(native.WRITE_LABELS))
        self.assertTrue(self.broker.PUB.COL.WRITE_OPS - {self.broker.PUB.COL.DELETE_OP} <= operations)
        with patch.object(self.broker.PUB, 'handle_request') as send:
            for op in operations | {'future_unsupported_write'}:
                with self.subTest(op=op), self.assertRaises(self.broker.SafeError):
                    gate.execute(op, 'FAKE', self.args, None)
            send.assert_not_called()
            with self.assertRaises(self.broker.SafeError):
                gate.authorize('comment_reply', 'FAKE', self.args, self.context)
            gate.execute('video_status', 'FAKE', {'video_id': 'video123456'}, None)
            send.assert_called_once()
        proxy = object.__new__(native.CoreProxy)
        proxy.forms = False
        with self.assertRaises(native.local.ManagerError):
            proxy.call(self.parent)

    def test_approval_is_short_lived_exact_and_consumed_even_on_failure(self):
        from unittest.mock import patch
        gate = self.broker.WriteGate(())
        op, args = 'comment_reply', self.args
        with patch.object(gate, 'ask'), patch.object(self.broker.PUB, 'handle_request') as send:
            for change in (dict(reply_text='Other text'), dict(parent_comment_id='other'),
                           dict(video_id='other123456'), dict(channel_id='UC'+'b'*22)):
                gate.authorize(op, 'FAKE', args, self.context)
                with self.assertRaises(self.broker.SafeError):
                    gate.execute(op, 'FAKE', dict(args, **change), None)
                with self.assertRaises(self.broker.SafeError):
                    gate.execute(op, 'FAKE', args, None)
            gate.authorize(op, 'FAKE', args, self.context)
            with self.assertRaises(self.broker.SafeError):
                gate.execute(op, 'OTHER', args, None)
            gate.authorize(op, 'FAKE', args, self.context)
            with patch.object(self.broker.time, 'monotonic', return_value=gate.pending[1]+1):
                with self.assertRaises(self.broker.SafeError):
                    gate.execute(op, 'FAKE', args, None)
            send.assert_not_called()
            gate.authorize(op, 'FAKE', args, self.context)
            send.side_effect = OSError('Lost acknowledgement')
            with self.assertRaises(OSError):
                gate.execute(op, 'FAKE', args, None)
            with self.assertRaises(self.broker.SafeError):
                gate.execute(op, 'FAKE', args, None)
            send.assert_called_once()

    def test_upload_only_continues_the_same_file_session_and_plan(self):
        from unittest.mock import patch
        gate = self.broker.WriteGate(())
        file = dict(name='video.mp4', sha256='a'*64, size=123)
        start = dict(file=file, metadata={})
        chunk = dict(file=file, session='fixture', offset=0)
        with patch.object(gate, 'ask') as ask, patch.object(self.broker.PUB, 'handle_request', return_value={'session':'fixture'}):
            gate.authorize('upload_start', 'FAKE', start, self.context)
            gate.execute('upload_start', 'FAKE', start, None)
            for offset in (0, 90):
                args = dict(chunk, offset=offset)
                gate.authorize('upload_chunk', 'FAKE', args, self.context)
                gate.execute('upload_chunk', 'FAKE', args, None)
            self.assertEqual(ask.call_count, 1)
            ask.side_effect = self.broker.SafeError('No new permission')
            for change in (dict(session='other'), dict(file=dict(file, sha256='b'*64))):
                with self.assertRaises(self.broker.SafeError):
                    gate.authorize('upload_chunk', 'FAKE', dict(chunk, **change), self.context)
            with self.assertRaises(self.broker.SafeError):
                gate.authorize('upload_chunk', 'FAKE', chunk, dict(self.context, plan_id='a'*64))
            with self.assertRaises(self.broker.SafeError):
                gate.authorize('upload_start', 'FAKE', start, self.context)
            with self.assertRaises(self.broker.SafeError):
                gate.authorize('finalize', 'FAKE', {}, self.context)

    def test_broker_pipe_to_host_requires_exact_form_and_target(self):
        import os
        from concurrent.futures import ThreadPoolExecutor
        from unittest.mock import patch, Mock
        proxy = object.__new__(native.CoreProxy)
        proxy.forms = proxy.modern = True
        proxy.questions, send = os.pipe()
        receive, proxy.answers = os.pipe()
        for fd in (proxy.questions, send, receive, proxy.answers):
            self.addCleanup(os.close, fd)
        proxy.challenges = native.HostInput(proxy.questions)
        proxy.host = Mock()
        gate = self.broker.WriteGate((send, receive))
        self.args['reply_text'] = 'Long reply ' * 800
        op = 'comment_reply'
        with ThreadPoolExecutor(max_workers=1) as pool, patch.object(self.broker.PUB, 'handle_request') as send_write:
            for case in ('decline', 'cancel', 'unchecked', 'wrong_phrase', 'wrong_id', 'wrong_plan', 'accept'):
                def client(data, flush):
                    form = json.loads(data)
                    if form['method'] != 'elicitation/create':
                        return
                    schema = form['params']['requestedSchema']
                    self.assertNotIn('FAKE_BEARER', data)
                    self.assertIn(self.args['reply_text'], form['params']['message'])
                    self.assertIn(self.args['parent_comment_id'], form['params']['message'])
                    self.assertFalse(schema['properties']['approve_write']['default'])
                    self.assertNotIn('default', schema['properties']['typed_phrase'])
                    phrase = schema['properties']['typed_phrase']['title'][5:]
                    fields = dict(typed_phrase='incorrect' if case == 'wrong_phrase' else phrase,
                                  approve_write=case != 'unchecked')
                    answer = dict(jsonrpc='2.0', id='stale' if case == 'wrong_id' else form['id'],
                                  result=dict(action=case if case in ('decline','cancel') else 'accept', content=fields))
                    proxy.host.read.return_value = json.dumps(answer).encode()
                request = deepcopy(self.parent)
                if case == 'wrong_plan':
                    request['params']['arguments']['plan_id'] = 'e'*64
                pending = pool.submit(gate.authorize, op, 'FAKE_BEARER', self.args, self.context)
                with patch.object(native, 'print', create=True, side_effect=client):
                    proxy._consent(request)
                if case != 'accept':
                    with self.assertRaises(self.broker.SafeError):
                        pending.result(timeout=1)
                    self.assertIsNone(gate.pending)
                    send_write.assert_not_called()
                else:
                    pending.result(timeout=1)
                    gate.execute(op, 'FAKE_BEARER', self.args, None)
                    send_write.assert_called_once()


if __name__=='__main__':
    import sys
    if len(sys.argv) == 4 and sys.argv[1] == '--fictional-core':
        fictional_core()
    elif sys.argv[1:] == ['--form-only']:
        core = Core()
        core.forms = core.modern = True
        core.host = native.HostInput(sys.stdin.fileno())
        for line in iter(core.host.read, b''):
            request = json.loads(line)
            assert request['params']['name'] == native.FORM_TEST
            print(json.dumps(native.dispatch(request, None, core, 'fixture')), flush=True)
            assert not core.calls
    else:
        unittest.main()
