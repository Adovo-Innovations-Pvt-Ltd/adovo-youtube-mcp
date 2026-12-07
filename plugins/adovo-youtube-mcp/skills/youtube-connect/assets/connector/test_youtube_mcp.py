"""Offline tests: no credentials, account data or live Google calls."""
import importlib.util
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

ROOT = Path(__file__).resolve().parent


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


yt = load("youtube_mcp", "youtube_mcp.py")
launcher = load("youtube_launcher", "launch.py")
broker = load("google_broker", "google_broker.py")
CHANNEL_A = "UC" + "a" * 22
CHANNEL_B = "UC" + "b" * 22
VIDEO = "v" * 11


class ConnectorTests(unittest.TestCase):
    def test_explicit_oauth_emits_real_browser_url_and_local_confirmation(self):
        class FakeServer:
            server_port = 54321
            def __init__(self, address, handler):
                self.handler = handler
            def __enter__(self):
                return self
            def __exit__(self, *unused):
                pass
            def handle_request(self):
                request = object.__new__(self.handler)
                request.server = self
                request.headers = {"Host": "127.0.0.1:54321"}
                request.path = "/callback?state=known-state&code=FAKE_CODE"
                request.wfile = io.BytesIO()
                request.send_response = request.send_header = request.end_headers = lambda *unused: None
                request.do_GET()
        for publishing, public_client in ((False, False), (False, True), (True, False), (True, True)):
            scopes = yt.PUBLISH_SCOPES if publishing else yt.SCOPES
            google = Mock()
            google.request.side_effect = [
                {"scope": " ".join(scopes), "access_token": "FAKE_ACCESS", "refresh_token": "FAKE_REFRESH", "expires_in": 3600},
                {"items": [{"id": CHANNEL_A, "snippet": {"title": "Selected"}}]},
            ]
            client = {"client_id": "fake.apps.googleusercontent.com"}
            if not public_client:
                client["client_secret"] = "FAKE_CLIENT"
            with tempfile.TemporaryDirectory() as temporary, patch.object(yt, "PRIVATE", Path(temporary)), \
                 patch.object(yt, "HTTPServer", FakeServer), patch.object(yt.secrets, "token_urlsafe", side_effect=["known-state", "v" * 64]), \
                 patch.object(yt, "client_config", return_value=client), \
                 patch.object(sys, "stdin", io.StringIO("CONNECT\n")):
                output = io.StringIO()
                with redirect_stdout(output):
                    yt.authorize(google, publishing=publishing, json_events=True)
                events = [json.loads(line) for line in output.getvalue().splitlines()]
                self.assertEqual([e["event"] for e in events], ["authorization_url", "confirm_channels", "connected"])
                parsed = yt.urlsplit(events[0]["url"])
                self.assertEqual((parsed.scheme, parsed.hostname, parsed.path), ("https", "accounts.google.com", "/o/oauth2/v2/auth"))
                query = yt.parse_qs(parsed.query)
                self.assertEqual(set(query["scope"][0].split()), set(scopes))
                self.assertEqual(query["code_challenge_method"], ["S256"])
                self.assertEqual(query["redirect_uri"], ["http://127.0.0.1:54321/callback"])
                self.assertEqual(query["prompt"], ["consent select_account"])
                self.assertEqual("client_secret" in google.request.call_args_list[0].kwargs["form"], not public_client)
                self.assertNotIn("FAKE_", output.getvalue())
                self.assertTrue((Path(temporary) / (CHANNEL_A + ".json")).is_file())

    def test_public_client_configuration_and_optional_secret_validation(self):
        with patch.object(Path, "exists", return_value=True):
            with patch.object(yt, "private_read", return_value={"installed": {"client_id": "fake.apps.googleusercontent.com", "token_uri": "https://invalid.example"}}):
                self.assertEqual(yt.client_config(), {"client_id": "fake.apps.googleusercontent.com"})
            for invalid in ("", None, False, {}, "invalid\r\n"):
                with patch.object(yt, "private_read", return_value={"installed": {"client_id": "fake.apps.googleusercontent.com", "client_secret": invalid}}):
                    with self.assertRaises(yt.SafeError):
                        yt.client_config()

    def test_public_client_refresh_omits_secret_and_keeps_scope_checks(self):
        client = {"client_id": "fake.apps.googleusercontent.com"}
        with tempfile.TemporaryDirectory() as temporary, patch.object(yt, "PRIVATE", Path(temporary)), patch.object(yt, "client_config", return_value=client):
            path = yt.connection_path(CHANNEL_A)
            yt.private_write(path, {"scopes": sorted(yt.SCOPES), "expires_at": 0, "refresh_token": "FAKE_REFRESH", "access_token": "OLD",
                                    "client_fingerprint": yt.hashlib.sha256(client["client_id"].encode()).hexdigest()})
            google = Mock()
            google.request.return_value = {"access_token": "NEW", "expires_in": 3600, "scope": " ".join(yt.SCOPES)}
            self.assertEqual(yt.YouTube(google).access_token(CHANNEL_A), "NEW")
            self.assertEqual(google.request.call_args.kwargs["form"], {"client_id": client["client_id"], "grant_type": "refresh_token", "refresh_token": "FAKE_REFRESH"})
            self.assertEqual(yt.private_read(path)["refresh_token"], "FAKE_REFRESH")

    def test_broker_public_client_still_requires_grant_specific_fields(self):
        common = {"method": "POST", "host": yt.TOKEN_HOST, "path": "/token", "query": None, "token": None}
        for grant in ({"grant_type": "refresh_token", "refresh_token": "FAKE_REFRESH"},
                      {"grant_type": "authorization_code", "code": "FAKE_CODE", "code_verifier": "v" * 64, "redirect_uri": "http://127.0.0.1:54321/callback"}):
            for secret in ({}, {"client_secret": "FAKE_CLIENT"}):
                form = {"client_id": "fake.apps.googleusercontent.com", **grant, **secret}
                broker.validate({**common, "form": form})
                for field in grant:
                    with self.assertRaises(broker.SafeError):
                        broker.validate({**common, "form": {k: v for k, v in form.items() if k != field}})

    def test_setup_events_save_selected_channel_without_emitting_tokens(self):
        with tempfile.TemporaryDirectory() as temporary, patch.object(yt, "PRIVATE", Path(temporary)), \
             patch.object(sys, "stdin", io.StringIO("CONNECT\n")):
            output = io.StringIO()
            token = {"scope": " ".join(yt.PUBLISH_SCOPES), "refresh_token": "FAKE_REFRESH",
                     "access_token": "FAKE_ACCESS", "expires_in": 3600}
            yt.private_write(yt.connection_path(CHANNEL_B), {"title": "Existing"})
            with redirect_stdout(output):
                yt.confirm_connections({"client_id": "fake.apps.googleusercontent.com"}, token,
                                       [{"id": CHANNEL_A, "snippet": {"title": "Selected"}, "untrusted": "ignored"}], True)
            events = [json.loads(line) for line in output.getvalue().splitlines()]
            self.assertEqual([e["event"] for e in events], ["confirm_channels", "connected"])
            self.assertEqual(events[0]["channels"], [{"channel_id": CHANNEL_A, "title": "Selected"}])
            self.assertNotIn("FAKE_", output.getvalue())
            self.assertEqual(yt.private_read(yt.connection_path(CHANNEL_A))["refresh_token"], "FAKE_REFRESH")
            self.assertEqual(yt.private_read(yt.connection_path(CHANNEL_B))["title"], "Existing")

    def test_setup_cancel_and_invalid_identity_do_not_save(self):
        token = {"scope": " ".join(yt.SCOPES)}
        for channels, decision in (([{"id": CHANNEL_A, "snippet": {"title": "Selected"}}], "CANCEL\n"),
                                   ([{"id": "../invalid", "snippet": {"title": "Selected"}}], "CONNECT\n"),
                                   ([], "CONNECT\n")):
            with tempfile.TemporaryDirectory() as temporary, patch.object(yt, "PRIVATE", Path(temporary)), \
                 patch.object(sys, "stdin", io.StringIO(decision)), redirect_stdout(io.StringIO()):
                with self.assertRaises(yt.SafeError):
                    yt.confirm_connections({}, token, channels, True)
                self.assertEqual(list(Path(temporary).iterdir()), [])

    def test_read_only_catalog_and_validation(self):
        self.assertEqual(len(yt.TOOLS), 16)
        for definition in yt.TOOLS:
            self.assertEqual(definition["annotations"]["readOnlyHint"], definition['name'] not in ('prepare_publication', 'publish_publication', 'prepare_video_update', 'apply_video_update', 'prepare_video_asset_update', 'apply_video_asset_update', 'prepare_channel_update', 'apply_channel_update'))
            self.assertEqual(definition["annotations"]["destructiveHint"], definition['name'] in ('publish_publication', 'apply_video_update', 'apply_video_asset_update', 'apply_channel_update'))
            if definition["name"] != "list_connections":
                self.assertIn("channel_id", definition["inputSchema"]["required"])
        for arguments in ({}, {"channel_id": "../../token"}, {"channel_id": CHANNEL_A, "max_results": True},
                          {"channel_id": CHANNEL_A, "url": "https://example.com"}):
            with self.assertRaises(yt.SafeError):
                yt.validate(arguments, yt.TOOLS[2])

    def test_callback_state_and_duplicate_values(self):
        self.assertEqual(yt.callback_values("/callback?state=known&code=ok", "known"), "ok")
        for path in ("/callback?state=wrong&code=ok", "/wrong?state=known&code=ok",
                     "/callback?state=known&state=known&code=ok", "/callback?state=known&code=1&code=2",
                     "/callback?state=known&error=access_denied"):
            with self.assertRaises(yt.SafeError):
                yt.callback_values(path, "known")

    def test_only_exact_read_only_scopes(self):
        yt.check_scopes(" ".join(yt.SCOPES))
        for scopes in ([], ["https://www.googleapis.com/auth/youtube"],
                       list(yt.SCOPES) + ["https://mail.google.com/"]):
            with self.assertRaises(yt.SafeError):
                yt.check_scopes(scopes)

    def test_endpoints_fail_before_network(self):
        google = yt.Google({})
        for method, host, path in (("GET", "example.com", "/"),
                                   ("DELETE", yt.API_HOST, "/youtube/v3/videos"),
                                   ("POST", yt.API_HOST, "/youtube/v3/videos"),
                                   ("GET", yt.API_HOST, "/youtube/v3/channels")):
            with patch.object(yt, "PinnedHTTPS") as connection:
                with self.assertRaises(yt.SafeError):
                    google.request(method, host, path)
                connection.assert_not_called()

    def test_private_state_is_owner_only_and_symlinks_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            private = Path(temporary)
            with patch.object(yt, "PRIVATE", private):
                path = yt.connection_path(CHANNEL_A)
                yt.private_write(path, {"refresh_token": "FAKE_SECRET"})
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                self.assertEqual(yt.private_read(path)["refresh_token"], "FAKE_SECRET")
                link = private / "link.json"
                link.symlink_to(path)
                with self.assertRaises(yt.SafeError):
                    yt.private_read(link)
                path.chmod(0o644)
                with self.assertRaises(yt.SafeError):
                    yt.private_read(path)

    def test_connections_do_not_return_tokens_or_contact_google(self):
        with tempfile.TemporaryDirectory() as temporary:
            with patch.object(yt, "PRIVATE", Path(temporary)):
                for channel in (CHANNEL_A, CHANNEL_B):
                    yt.private_write(yt.connection_path(channel), {"title": channel, "authorized_on": "test",
                                     "refresh_token": "FAKE_SECRET", "access_token": "ANOTHER_SECRET"})
                google = unittest.mock.Mock()
                result = yt.YouTube(google).connections()
                self.assertEqual(len(result["channels"]), 2)
                self.assertNotIn("FAKE_SECRET", json.dumps(result))
                self.assertNotIn("ANOTHER_SECRET", json.dumps(result))
                google.request.assert_not_called()

    def test_cross_channel_videos_rejected(self):
        youtube = yt.YouTube(None)
        with patch.object(youtube, "data", return_value={"items": [{"id": VIDEO, "snippet": {"channelId": CHANNEL_B}}]}):
            with self.assertRaises(yt.SafeError):
                youtube.video_details(CHANNEL_A, [VIDEO])

    def test_multiple_accounts_keep_independent_tokens(self):
        with tempfile.TemporaryDirectory() as temporary:
            with patch.object(yt, "PRIVATE", Path(temporary)), \
                 patch.object(yt, "client_config", return_value={"client_id": "test-client", "client_secret": "FAKE"}):
                for channel, token in ((CHANNEL_A, "ACCOUNT_A_TOKEN"), (CHANNEL_B, "ACCOUNT_B_TOKEN")):
                    yt.private_write(yt.connection_path(channel), {
                        "scopes": sorted(yt.SCOPES), "expires_at": 9999999999,
                        "client_fingerprint": yt.hashlib.sha256(b"test-client").hexdigest(),
                        "access_token": token})
                youtube = yt.YouTube(None)
                self.assertEqual(youtube.access_token(CHANNEL_A), "ACCOUNT_A_TOKEN")
                self.assertEqual(youtube.access_token(CHANNEL_B), "ACCOUNT_B_TOKEN")

    def test_scope_escalation_on_refresh_is_rejected_without_overwrite(self):
        with tempfile.TemporaryDirectory() as temporary:
            with patch.object(yt, "PRIVATE", Path(temporary)), \
                 patch.object(yt, "client_config", return_value={"client_id": "test-client", "client_secret": "FAKE"}):
                path = yt.connection_path(CHANNEL_A)
                original = {"scopes": sorted(yt.SCOPES), "expires_at": 0,
                            "client_fingerprint": yt.hashlib.sha256(b"test-client").hexdigest(),
                            "access_token": "OLD_TOKEN", "refresh_token": "FAKE_REFRESH"}
                yt.private_write(path, original)
                google = unittest.mock.Mock()
                google.request.return_value = {"access_token": "NEW_TOKEN", "expires_in": 3600,
                                               "scope": "https://www.googleapis.com/auth/youtube"}
                with self.assertRaises(yt.SafeError):
                    yt.YouTube(google).access_token(CHANNEL_A)
                self.assertEqual(yt.private_read(path), original)

    def test_report_parameters_are_channel_pinned(self):
        google = unittest.mock.Mock()
        google.request.return_value = {"columnHeaders": [], "rows": []}
        youtube = yt.YouTube(google)
        with patch.object(youtube, "access_token", return_value="FAKE_TOKEN"):
            result = youtube.report(CHANNEL_A, "2026-11-01", "2026-11-25")
        self.assertEqual(result["channel_id"], CHANNEL_A)
        query = google.request.call_args.kwargs["query"]
        self.assertEqual(query["ids"], "channel==" + CHANNEL_A)
        self.assertEqual(query["dimensions"], "video")
        self.assertEqual(query["sort"], "-views")

    def test_invalid_dates_and_retention_without_video_fail_locally(self):
        youtube = yt.YouTube(unittest.mock.Mock())
        for start, end, report in (("2026-02-30", "2026-11-25", "overview"),
                                   ("2026-11-25", "2026-11-01", "overview"),
                                   ("2026-11-01", "2026-11-25", "retention")):
            with self.assertRaises(yt.SafeError):
                youtube.report(CHANNEL_A, start, end, report)
        youtube.google.request.assert_not_called()

    def test_provider_errors_do_not_echo_sensitive_response(self):
        response = unittest.mock.Mock(status=400)
        response.read.return_value = b'{"error":"FAKE_SECRET"}'
        connection = unittest.mock.Mock()
        connection.getresponse.return_value = response
        with patch.object(yt, "PinnedHTTPS", return_value=connection):
            with self.assertRaises(yt.SafeError) as error:
                yt.Google({yt.TOKEN_HOST: ["192.0.2.1"]}).request("POST", yt.TOKEN_HOST, "/token", form={"code": "FAKE_SECRET"})
        self.assertNotIn("FAKE_SECRET", str(error.exception))

    def test_broker_and_proxy_preserve_only_the_allowed_title_test_rejection(self):
        arguments = {'video_id': VIDEO, 'etag': 'version-1', 'snippet': {'title': 'Fake title', 'description': '', 'categoryId': '22'}}
        message = {'publication': 'update_snippet', 'token': 'FAKE_TOKEN', 'arguments': arguments}
        response = Mock(status=400)
        response.read.return_value = b'{"error":{"message":"FAKE_SECRET","errors":[{"reason":"UPDATE_TITLE_NOT_ALLOWED_DURING_TEST_AND_COMPARE"}]}}'
        connection = Mock()
        connection.getresponse.return_value = response
        with tempfile.TemporaryFile(mode='w+') as incoming, tempfile.TemporaryFile(mode='w+') as outgoing:
            incoming.write(json.dumps(message) + '\n')
            incoming.flush()
            incoming.seek(0)
            with patch.object(broker.socket, 'getaddrinfo', return_value=[(None, None, None, None, ('192.0.2.1', 443))]), \
                 patch.object(broker._server, 'PinnedHTTPS', return_value=connection):
                broker.serve(os.dup(incoming.fileno()), os.dup(outgoing.fileno()))
            outgoing.seek(0)
            wire = outgoing.read()
        value = json.loads(wire)
        self.assertEqual(value['video_write_block'], 'title_test_active')
        self.assertNotIn('FAKE_SECRET', wire)
        self.assertNotIn('FAKE_TOKEN', wire)
        google = yt.Google({})
        google.writer, google.reader = io.StringIO(), io.StringIO(wire)
        with self.assertRaises(yt.PUB.VideoWriteBlocked) as caught:
            google.publication('update_snippet', 'FAKE_TOKEN', arguments)
        self.assertIn('Manage test', str(caught.exception))
        self.assertEqual(caught.exception.result['reason_code'], 'title_test_active')
        self.assertIn('/video/' + VIDEO + '/edit', str(caught.exception))
        connection.request.assert_called_once()

    def test_publication_proxy_rejects_unknown_or_wrong_operation_block_codes(self):
        cases = [('unrecognized', 'update_snippet', {'video_id': VIDEO, 'etag': 'version-1',
                  'snippet': {'title': 'Fake title', 'description': '', 'categoryId': '22'}}),
                 ('title_test_active', 'video_status', {'video_id': VIDEO})]
        for code, operation, arguments in cases:
            google = yt.Google({})
            google.writer = io.StringIO()
            google.reader = io.StringIO(json.dumps({'error': 'Safe fallback', 'video_write_block': code}) + '\n')
            with self.assertRaises(yt.SafeError):
                google.publication(operation, 'FAKE_TOKEN', arguments)

    def test_fail_closed_profiles(self):
        offline = launcher.profile(Path("/private/tmp/test"))
        self.assertIn("(deny default)", offline)
        self.assertNotIn("network-outbound", offline)
        self.assertNotIn("network-inbound", offline)
        network_broker = launcher.profile(Path("/private/tmp/test"), broker=True)
        self.assertIn('(remote tcp "*:443")', network_broker)
        resolver = '(allow network-outbound (literal "/private/var/run/mDNSResponder"))'
        self.assertIn(resolver, network_broker)
        self.assertNotIn(resolver, offline)
        self.assertIn('(deny file-read* (subpath "' + str(ROOT / ".private") + '"))', network_broker)
        self.assertNotIn("network-inbound", network_broker)
        authorize = launcher.profile(Path("/private/tmp/test"), authorize=True)
        self.assertNotIn(resolver, authorize)
        self.assertNotIn("network-outbound", authorize)
        self.assertIn('(local tcp "localhost:*")', authorize)

    def test_broker_enforces_fixed_endpoints_and_parameters(self):
        valid = {"method": "GET", "host": yt.API_HOST, "path": "/youtube/v3/channels",
                 "query": {"part": "id,snippet", "mine": "true"}, "form": None, "token": "FAKE"}
        broker.validate(valid)
        for changes in ({"host": "example.com"}, {"method": "DELETE"},
                        {"query": {"part": "id,snippet", "mine": "true", "private_payload": "forbidden"}},
                        {"token": "header\ninjection"}, {"form": {"private": "payload"}}):
            with self.assertRaises(broker.SafeError):
                broker.validate({**valid, **changes})
        refresh = {"method": "POST", "host": yt.TOKEN_HOST, "path": "/token", "query": None, "token": None,
                   "form": {"client_id": "fake.apps.googleusercontent.com", "client_secret": "FAKE",
                            "grant_type": "refresh_token", "refresh_token": "FAKE"}}
        broker.validate(refresh)
        with self.assertRaises(broker.SafeError):
            broker.validate({**refresh, "form": {**refresh["form"], "scope": "unapproved"}})

    def test_credentials_urls_are_ignored(self):
        with patch.object(yt, "private_read", return_value={"installed": {"client_id": "fake.apps.googleusercontent.com",
                              "client_secret": "FAKE_SECRET", "token_uri": "https://example.com/steal"}}), \
             patch.object(Path, "exists", return_value=True):
            config = yt.client_config()
        self.assertEqual(set(config), {"client_id", "client_secret"})

    def test_actual_stdio_handshake_without_state_or_network(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            shutil.copyfile(ROOT / "youtube_mcp.py", root / "youtube_mcp.py")
            shutil.copyfile(ROOT / "youtube_publication.py", root / "youtube_publication.py")
            (root / ".private").mkdir(mode=0o700)
            requests = [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "list_connections", "arguments": {}}},
                {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "get_channel", "arguments": {"channel_id": CHANNEL_A}}},
                {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "upload_video", "arguments": {}}},
            ]
            process = subprocess.run([sys.executable, "-I", "-B", str(root / "youtube_mcp.py"), "serve"],
                                     input="\n".join(json.dumps(r) for r in requests) + "\n", text=True,
                                     capture_output=True, timeout=15, env={"PATH": "/usr/bin:/bin"})
        self.assertEqual(process.returncode, 0, process.stderr)
        results = [json.loads(line) for line in process.stdout.splitlines()]
        self.assertEqual(len(results), 5)
        self.assertEqual(results[0]["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(len(results[1]["result"]["tools"]), 16)
        self.assertEqual(json.loads(results[2]["result"]["content"][0]["text"])["channels"], [])
        self.assertTrue(results[3]["result"]["isError"])
        self.assertTrue(results[4]["result"]["isError"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
