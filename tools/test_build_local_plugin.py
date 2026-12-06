"""Compatibility packages contain reviewed source and explicit local startup paths."""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

spec=importlib.util.spec_from_file_location('local_builder',Path(__file__).with_name('build_local_plugin.py'))
builder=importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


class LocalPackageTests(unittest.TestCase):
    def fixture(self,root):
        source=root/'source'; source.mkdir()
        (source/'plugin.json').write_text(json.dumps({'name':'fake-plugin','version':'1.6.2','description':'Fake fixture',
            'extensions':{'com.openai':{'interface':{'displayName':'Fake plugin'}}}}))
        (source/'mcp.json').write_text('{"mcpServers":{}}')
        (source/'SHA256SUMS').write_text(''.join(hashlib.sha256((source/name).read_bytes()).hexdigest()+'  '+name+'\n' for name in ('plugin.json','mcp.json')))
        return source

    def test_builds_legacy_metadata_with_safe_absolute_startup(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary); source=self.fixture(root); output=root/'output'
            before={p.name:p.read_bytes() for p in source.iterdir()}
            value=builder.build(source,output,Path(sys.executable))
            self.assertFalse((output/'plugin.json').exists())
            overlay=json.loads((output/'.codex-plugin/plugin.json').read_text())
            self.assertEqual(overlay['name'],'fake-plugin')
            self.assertEqual(overlay['mcpServers'],'./.mcp.json')
            server=json.loads((output/'.mcp.json').read_text())['mcpServers']['youtube_local']
            self.assertTrue(Path(server['command']).is_absolute())
            self.assertEqual(server['args'][2],str(output/'skills/youtube-connect/scripts/setup.py'))
            self.assertNotIn('${',json.dumps(server))
            for line in (output/'SHA256SUMS').read_text().splitlines():
                digest,name=line.split('  ',1)
                self.assertEqual(hashlib.sha256((output/name).read_bytes()).hexdigest(),digest)
            self.assertEqual(before,{p.name:p.read_bytes() for p in source.iterdir()})
            self.assertFalse(value['credentials_copied'])

    def test_existing_output_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary); source=self.fixture(root); output=root/'output'; output.mkdir()
            (output/'keep').write_text('KEEP')
            with self.assertRaises(ValueError):builder.build(source,output,Path(sys.executable))
            self.assertEqual((output/'keep').read_text(),'KEEP')

    def test_unlisted_private_or_changed_source_is_rejected(self):
        for private in (True,False):
            with self.subTest(private=private),tempfile.TemporaryDirectory() as temporary:
                root=Path(temporary); source=self.fixture(root); output=root/'output'
                if private:
                    (source/'client_secret.json').write_text('FAKE_ONLY')
                else:
                    (source/'mcp.json').write_text('CHANGED')
                with self.assertRaises(ValueError):builder.build(source,output,Path(sys.executable))
                self.assertFalse(output.exists())


if __name__=='__main__':unittest.main()
