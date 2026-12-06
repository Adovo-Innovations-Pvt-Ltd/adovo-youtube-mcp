"""Build a credential-free compatibility package for a local Codex desktop install."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys

SOURCE = Path(__file__).resolve().parents[1] / 'plugins/adovo-youtube-mcp'


def build(source, output, python):
    source, output, python = source.resolve(), output.absolute(), python.resolve()
    if output.exists() or output.is_symlink() or not output.parent.is_dir():
        raise ValueError('Choose a new package directory under an existing local folder.')
    for parent in output.parents:
        if parent.is_symlink():
            raise ValueError('Package paths must not contain symlinks.')
    manifest = json.loads((source / 'plugin.json').read_text())
    names = {}
    for line in (source / 'SHA256SUMS').read_text().splitlines():
        digest, name = line.split('  ', 1)
        path = source / name
        if (name in names or Path(name).is_absolute() or '..' in Path(name).parts or path.is_symlink() or
            any(part in ('.private', 'uploads', '.env') for part in Path(name).parts) or
            path.name in ('google-desktop-client.json', 'client_secret.json') or
            hashlib.sha256(path.read_bytes()).hexdigest() != digest):
            raise ValueError('Review the exact credential-free source manifest before building.')
        names[name] = digest
    actual = {str(path.relative_to(source)) for path in source.rglob('*') if path.is_file()}
    if actual != set(names) | {'SHA256SUMS'}:
        raise ValueError('Unexpected files in the source package.')
    output.mkdir(mode=0o700)
    try:
        for name in names:
            if name == 'plugin.json':
                continue
            path = output / name
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / name, path)
            path.chmod(0o755 if name == 'bin/start' else 0o644)
        overlay = {**manifest['extensions']['com.openai'],
                   **{key: manifest[key] for key in ('name', 'version', 'description')},
                   'skills': './skills', 'mcpServers': './.mcp.json'}
        (output / '.codex-plugin').mkdir()
        (output / '.codex-plugin/plugin.json').write_text(json.dumps(overlay, indent=2) + '\n')
        (output / '.mcp.json').write_text(json.dumps({'mcpServers': {'youtube_local': {
            'command': str(python), 'args': ['-I', '-B', str(output / 'skills/youtube-connect/scripts/setup.py'),
                                          'serve', '--plugin-managed'], 'cwd': str(output)}}}, indent=2) + '\n')
        paths = sorted(str(path.relative_to(output)) for path in output.rglob('*') if path.is_file())
        (output / 'SHA256SUMS').write_text(''.join(hashlib.sha256((output / name).read_bytes()).hexdigest() + '  ' + name + '\n' for name in paths))
    except BaseException:
        shutil.rmtree(output)
        raise
    return {'version': manifest['version'], 'package': str(output),
            'sha256': hashlib.sha256((output / 'SHA256SUMS').read_bytes()).hexdigest(),
            'local_absolute_paths': True, 'credentials_copied': False, 'google_sign_in_started': False}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(build(SOURCE, args.output, Path(sys.executable))))
