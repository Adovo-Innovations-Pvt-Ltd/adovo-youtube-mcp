"""Offline installer acceptance tests; all client/channel values are fake."""
import importlib.util
from contextlib import redirect_stdout
import io
import json
import re
import selectors
import shutil
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import patch

SKILL = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("youtube_setup", SKILL / "scripts/setup.py")
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


class SetupTests(unittest.TestCase):
    def test_exact_reviewed_upgrades_preserve_private_state_and_config(self):
        for registered, legacy in ((registered, legacy) for registered in (False, True) for legacy in ('1.5.2', '1.5.3', '1.6.0')):
            with self.subTest(registered=registered, legacy=legacy), tempfile.TemporaryDirectory() as temporary:
                home = Path(temporary)
                config = home / '.codex/config.toml'
                config.parent.mkdir(mode=0o700)
                setup.write_new(config, b'model = "keep"\n[mcp_servers.other]\ncommand = "keep"\n')
                root = Path(setup.install(home, '4' * 24, managed=True, allow_unconfigured=True)['connector'])
                if registered:
                    moved = home / 'existing/connector'
                    moved.parent.mkdir()
                    root.rename(moved)
                    root = moved
                    config.write_bytes(setup.edited_config(config.read_bytes(), root, Path(sys.executable)))
                fixture = json.loads((SKILL / 'tests/fixtures/core-v1.6.0.json').read_text())
                (root / 'youtube_collections.py').unlink()
                self.assertEqual(set(fixture['files']), setup.LEGACY_CORE)
                for name, value in fixture['files'].items():
                    self.assertEqual(setup.hashlib.sha256(value.encode()).hexdigest(), setup.PREVIOUS_160[name])
                    (root / name).write_text(value)
                source = root / 'youtube_mcp.py'
                current = source.read_bytes()
                version = re.search(rb'^VERSION = "([0-9.]+)"$', current, re.M)[1].decode()
                marker = ('VERSION = "' + version + '"').encode()
                self.assertEqual(current.count(marker), 1)
                if legacy != '1.6.0':
                    start, end = current.index(b'def confirm_connections('), current.index(b'def authorize(')
                    current = current[:start] + (SKILL / 'tests/fixtures/legacy-confirm.py.txt').read_bytes() + current[end:]
                    current = current.replace(b'import fcntl\n', b'').replace(marker, ('VERSION = "' + legacy + '"').encode())
                    current = current.replace(b'Authorization received. Close this tab and return to the channel manager or setup chat that started this connection to confirm the channel.',
                                              b'Authorization received. Close this tab and return to your YouTube setup chat to confirm the channel.')
                source.write_bytes(current)
                (root / 'SHA256SUMS').write_text(''.join(
                    setup.hashlib.sha256((root / name).read_bytes()).hexdigest() + '  ' + name + '\n'
                    for name in sorted(setup.LEGACY_CORE)))
                self.assertEqual(setup.hashes(root), {'1.5.2': setup.PREVIOUS_152, '1.5.3': setup.PREVIOUS_153,
                                                    '1.6.0': setup.PREVIOUS_160}[legacy])
                fixtures = {
                    root / '.private/client_secret.json': b'{"installed":{"client_id":"fake.apps.googleusercontent.com","client_secret":"FAKE_APP"}}',
                    root / '.private' / ('UC' + 'a' * 22 + '.json'): b'{"refresh_token":"FAKE_KEEP"}',
                    root / '.private/pending-test.json': b'{"phase":"prepared","fixture":true}',
                    root / 'uploads/fixture.txt': b'FAKE_MEDIA_MARKER',
                }
                for path, data in fixtures.items():
                    setup.write_new(path, data)
                previous_config = config.read_bytes()
                result = setup.install(home, '5' * 24, managed=True)
                self.assertEqual(Path(result['connector']), root)
                self.assertFalse(result['google_sign_in_started'])
                self.assertEqual(setup.hashes(root), setup.hashes(setup.PAYLOAD))
                self.assertEqual(config.read_bytes(), previous_config)
                for path, data in fixtures.items():
                    self.assertEqual(path.read_bytes(), data)
                    self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_reviewed_previous_version_upgrade_preserves_grants(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            package = home / 'package'
            (package / 'assets').mkdir(parents=True)
            setup.write_new(package / 'assets/google-desktop-client.json', json.dumps({'installed': {'client_id': 'fake.apps.googleusercontent.com'}}).encode())
            with patch.object(setup, 'SKILL', package):
                root = Path(setup.install(home, '2' * 24, managed=True)['connector'])
                source = root / 'youtube_mcp.py'
                source.write_bytes(source.read_bytes() + b'\n')
                lines = []
                for name in sorted(setup.CORE):
                    lines.append(setup.hashlib.sha256((root / name).read_bytes()).hexdigest() + '  ' + name)
                (root / 'SHA256SUMS').write_text('\n'.join(lines) + '\n')
                previous = setup.hashes(root)
                grant = root / '.private' / ('UC' + 'a' * 22 + '.json')
                setup.write_new(grant, b'{"refresh_token":"FAKE_KEEP"}')
                before = grant.read_bytes()
                with patch.object(setup, 'PREVIOUS_170', previous):
                    setup.install(home, '3' * 24, managed=True)
                self.assertEqual(grant.read_bytes(), before)
                self.assertEqual(setup.hashes(root), setup.hashes(setup.PAYLOAD))

    def test_running_server_discovers_two_channel_grants_with_different_access_without_restart(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            package = home / "package"
            (package / "assets").mkdir(parents=True)
            client = {"client_id": "fake.apps.googleusercontent.com", "client_secret": "FAKE_APP"}
            setup.write_new(package / "assets/google-desktop-client.json", json.dumps({"installed": client}).encode())
            with patch.object(setup, "SKILL", package):
                root = Path(setup.install(home, "1" * 24, managed=True)["connector"])
            spec = importlib.util.spec_from_file_location("onboarding_fixture", root / "youtube_mcp.py")
            connector = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(connector)
            # The outer offline runner contains this fixture; macOS refuses nested sandbox-exec.
            process = subprocess.Popen([sys.executable, "-I", "-B", str(root / "youtube_mcp.py"), "serve"],
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       env={"PATH": "/usr/bin:/bin"})
            selector = selectors.DefaultSelector()
            selector.register(process.stdout, selectors.EVENT_READ)
            request_id = 0

            def rpc(method, params):
                nonlocal request_id
                request_id += 1
                process.stdin.write((json.dumps({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}) + "\n").encode())
                process.stdin.flush()
                self.assertTrue(selector.select(10), "Fixture server timed out")
                result = json.loads(process.stdout.readline())
                self.assertEqual(result["id"], request_id)
                return result["result"]

            def channels():
                result = rpc("tools/call", {"name": "list_connections", "arguments": {}})
                self.assertFalse(result.get("isError"))
                return json.loads(result["content"][0]["text"])["channels"]

            first, second = "UC" + "a" * 22, "UC" + "b" * 22
            first_channel = [{"id": first, "snippet": {"title": "Fake account A channel"}}]
            second_channel = [{"id": second, "snippet": {"title": "Fake account B channel"}}]
            token = {"scope": " ".join(connector.SCOPES), "access_token": "FAKE_ACCESS_A",
                     "refresh_token": "FAKE_ACCOUNT_A", "expires_in": 3600}
            publishing_token = {"scope": " ".join(connector.PUBLISH_SCOPES), "access_token": "FAKE_ACCESS_B",
                                "refresh_token": "FAKE_ACCOUNT_B", "expires_in": 3600}
            try:
                rpc("initialize", {"protocolVersion": "2025-06-18"})
                self.assertEqual(channels(), [])
                with patch.object(sys, "stdin", io.StringIO("CONNECT\n")), redirect_stdout(io.StringIO()):
                    connector.confirm_connections(client, token, first_channel, json_events=True)
                original = (root / ".private" / (first + ".json")).read_bytes()
                self.assertEqual([c["channel_id"] for c in channels()], [first])
                with patch.object(sys, "stdin", io.StringIO("CANCEL\n")), redirect_stdout(io.StringIO()):
                    with self.assertRaises(connector.SafeError):
                        connector.confirm_connections(client, publishing_token, second_channel, json_events=True)
                self.assertEqual([c["channel_id"] for c in channels()], [first])
                self.assertFalse((root / ".private" / (second + ".json")).exists())
                with patch.object(sys, "stdin", io.StringIO("CONNECT\n")), redirect_stdout(io.StringIO()):
                    connector.confirm_connections(client, publishing_token, second_channel, json_events=True)
                saved = {c["channel_id"]: c for c in channels()}
                self.assertEqual(set(saved), {first, second})
                self.assertFalse(saved[first]["publishing_authorized"])
                self.assertTrue(saved[second]["publishing_authorized"])
                self.assertEqual((root / ".private" / (first + ".json")).read_bytes(), original)
                self.assertEqual(len(rpc("tools/list", {})["tools"]), 30)
                self.assertIsNone(process.poll())
            finally:
                selector.close()
                process.stdin.close()
                process.wait(timeout=10)
                process.stdout.close()
                process.stderr.close()

    def test_plugin_reuses_reviewed_legacy_path_without_copying_grants_or_editing_config(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            package = home / "package"
            (package / "assets").mkdir(parents=True)
            client = {"installed": {"client_id": "fake.apps.googleusercontent.com", "client_secret": "FAKE_DESKTOP"}}
            setup.write_new(package / "assets/google-desktop-client.json", json.dumps(client).encode())
            legacy = home / "legacy/connector"
            shutil.copytree(setup.PAYLOAD, legacy)
            (legacy / ".private").mkdir(mode=0o700)
            (legacy / "uploads").mkdir(mode=0o700)
            setup.write_new(legacy / ".private/client_secret.json", json.dumps(client).encode())
            grant = legacy / ".private" / ("UC" + "a" * 22 + ".json")
            setup.write_new(grant, b'{"refresh_token":"FAKE_GRANT_TO_KEEP"}')
            config = home / ".codex/config.toml"
            config.parent.mkdir(mode=0o700)
            registration = setup.edited_config(b'model = "keep"\n', legacy, Path(sys.executable))
            setup.write_new(config, registration)
            before = grant.read_bytes()
            with patch.object(setup, "SKILL", package), patch.object(setup.os, "execve", side_effect=AssertionError("No sign-in")):
                result = setup.install(home, "e" * 24, managed=True)
            self.assertEqual(Path(result["connector"]), legacy)
            self.assertEqual(grant.read_bytes(), before)
            self.assertEqual(config.read_bytes(), registration)
            self.assertFalse((home / "Library/Application Support/Adovo YouTube MCP").exists())

    def test_plugin_refuses_unknown_existing_registration_without_creating_new_state(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            foreign = home / "foreign"
            foreign.mkdir()
            (foreign / "launch.py").write_text("unknown source")
            config = home / ".codex/config.toml"
            config.parent.mkdir(mode=0o700)
            registration = setup.edited_config(b'', foreign, Path(sys.executable))
            setup.write_new(config, registration)
            with self.assertRaises((setup.SetupError, OSError)):
                setup.install(home, "f" * 24, managed=True)
            self.assertEqual((foreign / "launch.py").read_text(), "unknown source")
            self.assertEqual(config.read_bytes(), registration)
            self.assertFalse((home / "Library").exists())
    def test_packaged_config_can_use_archive_modes_but_installed_config_stays_private(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            package = home / "package"
            (package / "assets").mkdir(parents=True)
            bundled = package / "assets/google-desktop-client.json"
            bundled.write_text(json.dumps({"installed": {"client_id": "fake.apps.googleusercontent.com", "client_secret": "FAKE_DESKTOP"}}))
            bundled.chmod(0o644)
            with patch.object(setup, "SKILL", package):
                result = setup.install(home, "d" * 24, managed=True)
            installed = Path(result["connector"]) / ".private/client_secret.json"
            self.assertEqual(stat.S_IMODE(installed.stat().st_mode), 0o600)
            self.assertEqual(setup.client_configuration(installed)["installed"]["client_secret"], "FAKE_DESKTOP")
            installed.chmod(0o644)
            with self.assertRaises(setup.SetupError):
                setup.client_configuration(installed)
    def test_release_client_can_be_public_id_only(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "client.json"
            value = {"installed": {"client_id": "fake.apps.googleusercontent.com"}}
            setup.write_new(path, json.dumps(value).encode())
            self.assertEqual(setup.client_configuration(path), value)
    def test_config_edit_preserves_unrelated_tables_and_mcp_policies(self):
        raw = b'''# keep this comment
model = "example"
[mcp_servers.other]
command = "other"
[mcp_servers."youtube_local"]
command = "old"
args = ["old"]
disabled_tools = ["publish_publication"]
[mcp_servers.youtube_local.tools.publish_publication]
approval_mode = "prompt"
[projects."/example"]
trust_level = "trusted"
'''
        result = setup.edited_config(raw, Path("/example/connector"), Path("/example/python"))
        parsed = tomllib.loads(result.decode())
        self.assertEqual(parsed["mcp_servers"]["other"], {"command": "other"})
        self.assertEqual(parsed["mcp_servers"]["youtube_local"]["disabled_tools"], ["publish_publication"])
        self.assertEqual(parsed["mcp_servers"]["youtube_local"]["tools"]["publish_publication"]["approval_mode"], "prompt")
        self.assertEqual(parsed["projects"]["/example"], {"trust_level": "trusted"})
        self.assertIn(b"# keep this comment", result)
        self.assertEqual(setup.edited_config(result, Path("/example/connector"), Path("/example/python")), result)

    def test_multiline_header_lookalike_fails_without_writing(self):
        raw = b'note = """\n[mcp_servers.youtube_local]\nnot a table\n"""\n'
        with self.assertRaises((setup.SetupError, tomllib.TOMLDecodeError)):
            setup.edited_config(raw, Path("/example"), Path("/python"))

    def test_fresh_install_and_repeat_are_local_and_preserve_grants(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            package = home / "package"
            (package / "assets").mkdir(parents=True)
            client = package / "assets/google-desktop-client.json"
            setup.write_new(client, json.dumps({"installed": {"client_id": "fake.apps.googleusercontent.com", "client_secret": "FAKE_DESKTOP"}}).encode())
            config = home / ".codex/config.toml"
            config.parent.mkdir(mode=0o700)
            setup.write_new(config, b'model = "keep"\n[mcp_servers.other]\ncommand = "keep"\n')
            with patch.object(setup, "SKILL", package), patch.object(setup.subprocess, "run", side_effect=AssertionError("Install must not start sign-in or a process")), \
                 patch.object(setup.os, "execve", side_effect=AssertionError("Install must not start OAuth")):
                result = setup.install(home, "a" * 24)
                self.assertFalse(result["google_sign_in_started"])
                root = Path(result["connector"])
                channel = root / ".private" / ("UC" + "a" * 22 + ".json")
                setup.write_new(channel, b'{"refresh_token":"FAKE_CHANNEL"}')
                original = channel.read_bytes()
                first_config = config.read_bytes()
                setup.install(home, "b" * 24)
                self.assertEqual(channel.read_bytes(), original)
                self.assertEqual(config.read_bytes(), first_config)
                self.assertEqual(tomllib.loads(first_config.decode())["model"], "keep")
                self.assertEqual(stat.S_IMODE((root / ".private").stat().st_mode), 0o700)
                self.assertEqual(stat.S_IMODE((root / ".private/client_secret.json").stat().st_mode), 0o600)
                self.assertEqual(stat.S_IMODE(config.stat().st_mode), 0o600)
                self.assertEqual(setup.hashes(root), setup.hashes(setup.PAYLOAD))
                self.assertTrue(list(config.parent.glob("config.toml.youtube-backup-*")))

    def test_foreign_registration_and_symlink_are_not_overwritten(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            with self.assertRaises(setup.SetupError):
                setup.install_root(home, {"mcp_servers": {"youtube_local": {"command": "unknown", "args": ["unknown"]}}})
            target = home / "target"
            target.mkdir()
            (home / ".codex").symlink_to(target)
            with self.assertRaises(setup.SetupError):
                setup.configuration(home)
            self.assertEqual(list(target.iterdir()), [])

    def test_install_profile_has_no_network_and_only_selected_write_roots(self):
        home = Path("/Users/example")
        root = home / "Library/Application Support/Adovo YouTube MCP"
        profile = setup.install_profile(home, root, "a" * 24, Path("/private/tmp/example"))
        self.assertIn("(deny network*)", profile)
        self.assertNotIn("network-outbound", profile)
        self.assertNotIn('(subpath "/Users/example")', profile)
        self.assertNotIn("process-fork", profile)

    def test_setup_never_connects_without_explicit_flag(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            root = home / "connector"
            root.mkdir()
            (root / "launch.py").touch()
            with patch.object(sys, "argv", ["setup.py", "connect", "--home", str(home)]), \
                 patch.object(setup, "install_root", return_value=root), \
                 patch.object(setup.os, "execve", side_effect=AssertionError("OAuth must not start")):
                with self.assertRaisesRegex(setup.SetupError, "explicit user request"):
                    setup.main()

    def test_write_new_refuses_existing_or_symlink_targets(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "file"
            setup.write_new(path, b"original")
            with self.assertRaises(FileExistsError):
                setup.write_new(path, b"replaced")
            self.assertEqual(path.read_bytes(), b"original")
            link = path.with_name("link")
            link.symlink_to(path)
            with self.assertRaises(FileExistsError):
                setup.write_new(link, b"replaced")

    def test_plugin_bootstrap_can_expose_tools_without_credentials_or_config_edits(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            package = home / "package"
            (package / "assets").mkdir(parents=True)
            config = home / ".codex/config.toml"
            config.parent.mkdir(mode=0o700)
            setup.write_new(config, b'model = "untouched"\n')
            with patch.object(setup, "SKILL", package), patch.object(setup.subprocess, "run", side_effect=AssertionError("No sign-in")):
                result = setup.install(home, "c" * 24, managed=True, allow_unconfigured=True)
            self.assertTrue(result["registration_managed_by_plugin"])
            self.assertFalse(result["google_sign_in_started"])
            self.assertEqual(config.read_bytes(), b'model = "untouched"\n')
            self.assertEqual(list((Path(result["connector"]) / ".private").iterdir()), [])
            profile = setup.install_profile(home, Path(result["connector"]), "c" * 24, home / "temp", managed=True)
            writes = next(line for line in profile.splitlines() if line.startswith("(allow file-write*"))
            self.assertNotIn(str(config), writes)
            self.assertIn('(allow file-read* (literal ' + json.dumps(str(config)) + '))', profile)


    def test_manual_unconfigured_flag_reaches_contained_installer(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            for allow in (False, True):
                argv = ["setup.py", "install", "--home", str(home), "--plugin-managed"]
                if allow:
                    argv.append("--allow-unconfigured")
                with patch.object(sys, "argv", argv), \
                     patch.object(setup.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run, \
                     patch.object(setup.os, "execve", side_effect=AssertionError("No sign-in")):
                    self.assertEqual(setup.main(), 0)
                command = run.call_args.args[0]
                self.assertEqual("--allow-unconfigured" in command, allow)
                self.assertEqual(command[0], "/usr/bin/sandbox-exec")
                self.assertIn("--worker", command)
                self.assertIn("--plugin-managed", command)
                self.assertIn(str(home), command)


if __name__ == "__main__":
    unittest.main(verbosity=2)
