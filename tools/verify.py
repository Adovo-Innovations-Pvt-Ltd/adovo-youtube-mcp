"""Validate the exact source export and run fake-only tests without API calls."""
import hashlib
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / 'plugins/adovo-youtube-mcp'
SKILL = PLUGIN / 'skills/youtube-connect'


def verify_manifest(root, name):
    rows = {}
    for line in (root / name).read_text().splitlines():
        digest, relative = line.split('  ', 1)
        assert len(digest) == 64 and all(c in '0123456789abcdef' for c in digest)
        assert relative not in rows and not Path(relative).is_absolute() and '..' not in Path(relative).parts
        path = root / relative
        assert not path.is_symlink() and path.is_file(), relative
        assert hashlib.sha256(path.read_bytes()).hexdigest() == digest, 'Changed export: ' + relative
        rows[relative] = digest
    return rows


def main():
    assert sys.version_info >= (3, 11), 'Python 3.11+ is required.'
    expected = {line.split('  ', 1)[1] for line in (ROOT / 'SOURCE_SHA256SUMS').read_text().splitlines()}
    actual = {str(path.relative_to(ROOT)) for path in ROOT.rglob('*')
              if path.is_file() and '.git' not in path.relative_to(ROOT).parts}
    assert actual == expected | {'SOURCE_SHA256SUMS'}, 'Unexpected or missing files; inspect the export before sharing.'
    assert not any(Path(name).name in ('google-desktop-client.json', 'client_secret.json') or
                   '.private' in Path(name).parts or 'uploads' in Path(name).parts for name in expected)
    verify_manifest(ROOT, 'SOURCE_SHA256SUMS')
    verify_manifest(PLUGIN, 'SHA256SUMS')
    verify_manifest(SKILL / 'assets/connector', 'SHA256SUMS')
    license_text = (ROOT / 'LICENSE').read_bytes()
    assert license_text == (PLUGIN / 'LICENSE').read_bytes(), 'Plugin license differs from repository license.'
    assert license_text.startswith(b'MIT License\n\nCopyright (c) 2026 Adovo Innovations Pvt Ltd\n')
    upstream = SKILL / 'assets/connector/upstream/youtube-kit-c9f6673/LICENSE'
    assert hashlib.sha256(upstream.read_bytes()).hexdigest() == 'eddbae9655bacfc7dbc216f9e67b66e99024b1aa307faf053d392639c8b7ae4a', 'Upstream license changed.'
    for folder in (SKILL / 'assets/connector', SKILL / 'tests', ROOT / 'tools'):
        subprocess.run([sys.executable, '-I', '-B', '-m', 'unittest', 'discover', '-s', str(folder), '-p', 'test_*.py'], check=True)
    print('Exact source export and all test suites verified. No Google requests or sign-in were performed.')


if __name__ == '__main__':
    main()
