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


if __name__=='__main__':
    unittest.main()
