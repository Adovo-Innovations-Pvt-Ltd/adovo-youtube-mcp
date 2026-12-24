#!/usr/bin/env python3
"""Verify reviewed source, clean environment, and contain the YouTube connector."""
import argparse
import hashlib
import json
import os
import signal
import stat
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
REVIEWED = {"launch.py", "youtube_mcp.py", "google_broker.py", "youtube_publication.py", "youtube_collections.py", "test_youtube_mcp.py", "test_publication.py"}


def verify():
    expected = {}
    for line in (ROOT / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split("  ", 1)
        if name in expected or name not in REVIEWED or len(digest) != 64:
            raise RuntimeError("Invalid review manifest.")
        expected[name] = digest
    if set(expected) != REVIEWED:
        raise RuntimeError("Incomplete review manifest.")
    for name, digest in expected.items():
        path = ROOT / name
        if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise RuntimeError("Source changed: review and update hashes before running " + name)


def profile(scratch, authorize=False, broker=False):
    def subpath(path):
        return "(subpath " + json.dumps(str(path)) + ")"
    roots = ["/System", "/Library", "/usr", "/bin", "/sbin", "/dev", "/private/etc"]
    roots += [str(ROOT), str(Path(sys.base_prefix).resolve()), str(scratch)]
    lines = ["(version 1)", "(deny default)",
             "(allow sysctl-read mach-lookup ipc-posix-shm)",
             "(allow signal process-info* (target same-sandbox))",
             "(allow file-read-metadata file-test-existence)",
             '(allow file-read* (literal "/"))',
             "(allow file-read* file-map-executable " + " ".join(subpath(p) for p in roots) + ")",
             "(allow file-write* " + subpath(scratch) + ")",
             "(allow process-exec (literal " + json.dumps(str(Path(sys.executable).resolve())) + "))"]
    if broker:
        lines += ["(deny file-read* " + subpath(ROOT / ".private") + ")",
                  '(allow network-outbound (literal "/private/var/run/mDNSResponder"))',
                  '(allow network-outbound (remote tcp "*:443"))']
    else:
        lines.append("(allow file-write* " + subpath(ROOT / ".private") + ")")
    if not authorize and not broker:
        rights = Path.home() / 'Library/Application Support/Adovo YouTube MCP Rights'
        for register in (rights / 'exclusions.md', rights / 'claims.jsonl'):
            lines.append('(allow file-read* (literal ' + json.dumps(str(register)) + '))')
    if authorize and not broker:
        lines += ['(allow network-bind (local tcp "localhost:*"))',
                  '(allow network-inbound (local tcp "localhost:*"))']
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["serve", "authorize"])
    parser.add_argument("--offline", action="store_true", help="Disable the Google broker and all outbound networking.")
    parser.add_argument("--chat-fds", nargs=2, type=int, help=argparse.SUPPRESS)
    parser.add_argument("--allow-google", action="store_true", help="Authorize OAuth credentials/code/token exchange and channel identity lookup directly with Google.")
    parser.add_argument("--publishing", action="store_true", help="Request YouTube management consent for publication; does not upload any content.")
    parser.add_argument("--json-events", action="store_true", help="Emit authorization events for an interactive setup client.")
    args = parser.parse_args()
    chat = tuple(args.chat_fds or ())
    if chat and (args.mode != 'serve' or len(set(chat)) != 2 or
                 any(fd < 3 or not stat.S_ISFIFO(os.fstat(fd).st_mode) for fd in chat)):
        raise RuntimeError("Invalid chat confirmation pipes.")
    if args.publishing and args.mode != "authorize":
        raise RuntimeError("Publishing consent is an explicit authorization mode only.")
    if args.json_events and args.mode != "authorize":
        raise RuntimeError("Authorization events are an authorization mode only.")
    verify()
    if sys.platform != "darwin" or not Path("/usr/bin/sandbox-exec").is_file():
        raise RuntimeError("macOS sandbox-exec is required. No unrestricted fallback.")
    private = ROOT / ".private"
    if private.is_symlink() or not private.is_dir() or private.stat().st_uid != os.getuid() or private.stat().st_mode & 0o077:
        raise RuntimeError("Create .private with owner-only permissions (700).")
    if args.mode == "authorize" and (not args.allow_google or args.offline):
        raise RuntimeError("Authorization requires --allow-google and cannot run offline.")
    if args.mode == "authorize":
        client = private / "client_secret.json"
        if not client.is_file() or client.is_symlink():
            raise RuntimeError("Save your Google Desktop app OAuth JSON in .private/client_secret.json first.")
        os.chmod(client, 0o600)
    online = not args.offline and (args.mode == "authorize" or (private / "client_secret.json").is_file())
    def stop(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    with tempfile.TemporaryDirectory(prefix="youtube-mcp-") as temporary:
        scratch = Path(temporary).resolve()
        env = {"PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8", "LC_ALL": "en_US.UTF-8", "TMPDIR": str(scratch)}
        def command(script, authorize=False, broker=False):
            return ["/usr/bin/sandbox-exec", "-p", profile(scratch, authorize, broker),
                    sys.executable, "-I", "-B", str(ROOT / script)]
        broker_process = server = None
        descriptors = list(chat)
        try:
            server_args = command("youtube_mcp.py", args.mode == "authorize") + [args.mode]
            if args.publishing:
                server_args.append("--publishing")
            if args.json_events:
                server_args.append("--json-events")
            inherited = ()
            if online:
                request_read, request_write = os.pipe()
                response_read, response_write = os.pipe()
                descriptors.extend([request_read, request_write, response_read, response_write])
                broker_fds = (request_read, response_write, *chat)
                broker_process = subprocess.Popen(command("google_broker.py", broker=True) +
                    [str(fd) for fd in broker_fds], cwd=ROOT, env=env,
                    pass_fds=broker_fds, stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                for fd in broker_fds:
                    os.close(fd)
                descriptors = [request_write, response_read]
                inherited = (request_write, response_read)
                server_args += ["--broker-fds", "%s,%s" % inherited]
            server = subprocess.Popen(server_args, cwd=ROOT, env=env if args.mode == 'authorize' else dict(env, HOME=str(Path.home())), pass_fds=inherited)
            for fd in descriptors:
                os.close(fd)
            descriptors = []
            return server.wait()
        finally:
            for fd in descriptors:
                os.close(fd)
            for process in (server, broker_process):
                if process and process.poll() is None:
                    process.terminate()
                    process.wait(timeout=5)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception:
        print("YouTube MCP launch failed. Verify source hashes, .private permissions, client JSON and sandbox availability. No unrestricted fallback was used.", file=sys.stderr)
        sys.exit(1)
