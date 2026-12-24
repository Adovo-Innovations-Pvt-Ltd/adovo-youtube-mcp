"""Local installer and explicit OAuth entry point. No shell, downloads or telemetry."""
import argparse
from copy import deepcopy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import tomllib

SKILL = Path(__file__).resolve().parent.parent
PAYLOAD = SKILL / "assets" / "connector"
LEGACY_CORE = {"launch.py", "youtube_mcp.py", "google_broker.py", "youtube_publication.py", "test_youtube_mcp.py", "test_publication.py"}
CORE = LEGACY_CORE | {"youtube_collections.py"}
TOOLS = ["list_connections", "get_channel", "list_videos", "get_video_details", "get_analytics", "list_comments", "list_comment_replies", "prepare_comment_reply", "publish_comment_reply", "prepare_publication", "publish_publication", "get_publication_status", "prepare_video_update", "apply_video_update", "get_video_captions", "prepare_video_asset_update", "apply_video_asset_update", "get_channel_branding", "prepare_channel_update", "apply_channel_update"]
TOOLS += ['list_playlists', 'list_playlist_items', 'list_home_sections', 'prepare_playlist_update',
          'apply_playlist_update', 'prepare_home_layout', 'apply_home_layout',
          'prepare_playlist_deletion', 'apply_playlist_deletion', 'get_playlist_deletion_status']
PREVIOUS_APPROVED_REPLIES = {
    'google_broker.py': '32370429965bbdc24a03199a74c67dfc2db4251678db7019cb461a81fbb02f58',
    'launch.py': 'e3a9a66a55c43219ec302bea2b12d45ec3b3fa6fba6b546783b6c42509537500',
    'test_publication.py': 'ace00d2e55156e95f54f75a071eff17eb2911f180418bff02f11d89e2ab76256',
    'test_youtube_mcp.py': '52f2d45b5afc538e87aec000948c9d5c196327098ab5f9acfd86742a605f5d6a',
    'youtube_mcp.py': 'a7942b267ae3209ceb2a737d1b1c16403df9f7fc795d39888f9922ae3867bddd',
    'youtube_publication.py': '2df9fe4a4efb356a68f5af6d61a2d233daf07bf4e5d46ff4ae08a07694fd52e1',
}
PREVIOUS_110_PREVIEW = {
    'google_broker.py': 'c1ca9978800103158c5d2a6f749c71f674c914c04d2314c073db6af40ee4d96b',
    'launch.py': 'a0b0b8dfd95f1ee4c65100f5fe4f5807000e7380feaf584302906e8bb7d32ff3',
    'test_publication.py': '65fb75d138f4131f63989d447f5efcdec3d09a4b02b5af187ae0ca8abab2b8f1',
    'test_youtube_mcp.py': '7fc25b6b4aa8a0c316ca6c99de0a7a8914fcee2b5dfa36ac8bf8dca8b51a22a1',
    'youtube_collections.py': '622add816cfd0e8adae3d3ca8d874e1813413abd9327f3cc4a3e6224b445ac3f',
    'youtube_mcp.py': '5527581377429610f07aa23555889e763d7075d3f9b6858c892f287fdc6f651a',
    'youtube_publication.py': '9669567d825c7151bc6edc87d752c1b85901b016b3ea0e86f789d647926dc55c',
}
PREVIOUS_195 = {
    'google_broker.py': '0cf6bf0281b3f110b670addd94e0615b8cef791880a8e280357d1b63e4b77d06',
    'launch.py': 'a0b0b8dfd95f1ee4c65100f5fe4f5807000e7380feaf584302906e8bb7d32ff3',
    'test_publication.py': 'ace00d2e55156e95f54f75a071eff17eb2911f180418bff02f11d89e2ab76256',
    'test_youtube_mcp.py': '67b93b0a9ccbd3e8927449c3abb351bbd36f81e1eaf17cc399a1efa73b29dbd5',
    'youtube_collections.py': '516236ab4a310e535c8fe2a6ebf258018d32f7896e1dd1fc4652e198085858d0',
    'youtube_mcp.py': 'f9cb0c13bf80a5c02052d02f257d7ef7ed9295097a5e5120baf1fc632369b3e9',
    'youtube_publication.py': 'aa129d393510e1681d18a9a67660ade3d47a63f8bb6cac208b61149d70095019',
}
PREVIOUS_194 = {
    'google_broker.py': '0cf6bf0281b3f110b670addd94e0615b8cef791880a8e280357d1b63e4b77d06',
    'launch.py': 'a0b0b8dfd95f1ee4c65100f5fe4f5807000e7380feaf584302906e8bb7d32ff3',
    'test_publication.py': 'ace00d2e55156e95f54f75a071eff17eb2911f180418bff02f11d89e2ab76256',
    'test_youtube_mcp.py': '67b93b0a9ccbd3e8927449c3abb351bbd36f81e1eaf17cc399a1efa73b29dbd5',
    'youtube_collections.py': '06ea1fcddc930fc472dd2c953d02d0ef05c3a6ae4330dfc865d90c581f1f98da',
    'youtube_mcp.py': '0dbfa6203c8747f27c125ac2a1b3344d72d383b303994e520f6c1e1484fe00d7',
    'youtube_publication.py': 'aa129d393510e1681d18a9a67660ade3d47a63f8bb6cac208b61149d70095019',
}
PREVIOUS_193 = {
    'google_broker.py': '03660539ab14c2cc777952a622891ba2dbcbb4f3016a758ec64a6551211ecbeb',
    'launch.py': '6f1eb668dba469e10346d3a09365f6f318d6372a626023e235623d5879b70017',
    'test_publication.py': 'ace00d2e55156e95f54f75a071eff17eb2911f180418bff02f11d89e2ab76256',
    'test_youtube_mcp.py': 'eabad4dc9e2b553d43e8a311e2bd6141eedd13a9c0764f7b13b789efdd1c4b71',
    'youtube_collections.py': 'b12ecc1711115c6d9f1f80bbf96c130441fc87a2468901dff3b330e806ddf2c7',
    'youtube_mcp.py': 'dc83199bc170ac4259c43030fe8f08c96691ffeb5d0ed54ce1aeb2786b15ded3',
    'youtube_publication.py': 'aa129d393510e1681d18a9a67660ade3d47a63f8bb6cac208b61149d70095019',
}
PREVIOUS_192 = {
    'google_broker.py': '03660539ab14c2cc777952a622891ba2dbcbb4f3016a758ec64a6551211ecbeb',
    'launch.py': '6f1eb668dba469e10346d3a09365f6f318d6372a626023e235623d5879b70017',
    'test_publication.py': 'ace00d2e55156e95f54f75a071eff17eb2911f180418bff02f11d89e2ab76256',
    'test_youtube_mcp.py': 'eabad4dc9e2b553d43e8a311e2bd6141eedd13a9c0764f7b13b789efdd1c4b71',
    'youtube_collections.py': '75da30bcf3182d0796420665635891cd6382e2a70c4bc2f257ca0574cd17b360',
    'youtube_mcp.py': '2fa92a4f4a639f672a08d3c089793b35d8fe7eab7821958b9629c100402efcd1',
    'youtube_publication.py': 'aa129d393510e1681d18a9a67660ade3d47a63f8bb6cac208b61149d70095019',
}
PREVIOUS_191 = {
    'google_broker.py': '03660539ab14c2cc777952a622891ba2dbcbb4f3016a758ec64a6551211ecbeb',
    'launch.py': '6f1eb668dba469e10346d3a09365f6f318d6372a626023e235623d5879b70017',
    'test_publication.py': 'ace00d2e55156e95f54f75a071eff17eb2911f180418bff02f11d89e2ab76256',
    'test_youtube_mcp.py': '5671b798f5e9562cf320e5ba1e07f7f768611ef92f6d2dc6a566c09a66815046',
    'youtube_collections.py': '12d730de20f66a5c75a6d3ed0096c0e7eb3ff59f04ee1b1546d9a2628dc5bdb0',
    'youtube_mcp.py': '628fae97b9ffc253ab63c6733b2f80f0d06b274c488005f10598bd0657e04150',
    'youtube_publication.py': 'b517a5801e399a4d42057d3d63db09a046abe85e840878dc6ff41bced94cad00',
}
PREVIOUS_190 = {
    'google_broker.py': '03660539ab14c2cc777952a622891ba2dbcbb4f3016a758ec64a6551211ecbeb',
    'launch.py': 'af9647a766593db01d06d1f9cbe1841a89c32bdca877b1339382d623ce602e9f',
    'test_publication.py': 'ace00d2e55156e95f54f75a071eff17eb2911f180418bff02f11d89e2ab76256',
    'test_youtube_mcp.py': '5671b798f5e9562cf320e5ba1e07f7f768611ef92f6d2dc6a566c09a66815046',
    'youtube_collections.py': '3a5a7fe8b636a72f7aca9f5eb9647b2c7eacec36c465ec83a20aad459b53940f',
    'youtube_mcp.py': 'f55342837684eb9114dfa8bb2b2badaa70dd98bcdd30136aadfc6a6b039c1656',
    'youtube_publication.py': 'b517a5801e399a4d42057d3d63db09a046abe85e840878dc6ff41bced94cad00',
}
PREVIOUS_180 = {**PREVIOUS_APPROVED_REPLIES, 'youtube_mcp.py': 'e9e394323e9c9e465e8ecae3ea86899688f95cb501041ba6ba8809bf50ccce09'}
PREVIOUS_COMMENT_READ = {'google_broker.py': '32370429965bbdc24a03199a74c67dfc2db4251678db7019cb461a81fbb02f58', 'launch.py': 'e3a9a66a55c43219ec302bea2b12d45ec3b3fa6fba6b546783b6c42509537500', 'test_publication.py': 'ace00d2e55156e95f54f75a071eff17eb2911f180418bff02f11d89e2ab76256', 'test_youtube_mcp.py': 'ea45abe9ecc570f07949c0ade73d4aed3679ad4584c73dd97622b600bceab795', 'youtube_mcp.py': '10b7cb2441d97c6f6eec4e39990d16b4872beba3938bf7548548037440371f02', 'youtube_publication.py': '6df6df6791271ba26e877d320cbe884d17ab2a1c56e98c4e8df8d799d353007a'}
PREVIOUS_170 = {
    'google_broker.py': '091458684200d44ac479d0da216db495aa0a3561dce114c1e877f24871c5882b',
    'launch.py': 'e3a9a66a55c43219ec302bea2b12d45ec3b3fa6fba6b546783b6c42509537500',
    'test_publication.py': 'ace00d2e55156e95f54f75a071eff17eb2911f180418bff02f11d89e2ab76256',
    'test_youtube_mcp.py': '020d13d78c7bfeb5d9a959a68d6bc106e4569e6a21bf9e476da87b3d2e0173bd',
    'youtube_mcp.py': 'bb802195ea8cba0e0927d090fb974ac0484f4d2b689ad14a88cb611e010934eb',
    'youtube_publication.py': '6df6df6791271ba26e877d320cbe884d17ab2a1c56e98c4e8df8d799d353007a',
}
PREVIOUS_153 = {
    "google_broker.py": "03b4842e798889eea6936f2256dd10f369b65810a9a8a10312824d7ca5f48e54",
    "launch.py": "e3a9a66a55c43219ec302bea2b12d45ec3b3fa6fba6b546783b6c42509537500",
    "test_publication.py": "bd349c8acfb465f9ef3bbccb3f88a4218f9bd38051830c57a57e4c30f09719c5",
    "test_youtube_mcp.py": "d3c4eb5d8c2b59e6dc36fc299c41ca2809e1cc689f7c3ea1e1b079d95ce7716e",
    "youtube_mcp.py": "80cab2de1f35b37fd6381db7e57e95cb58c07d204baa44162ee41ae0a5329ca3",
    "youtube_publication.py": "b52231a326a0312deee7bf71bd146faeda433bd07de2a10476d049981b9d41f6"
}
PREVIOUS_160 = {**PREVIOUS_153, 'youtube_mcp.py': '8046a433858a134da726ac9f7115cf66db52e87c8742ff6d7852733b94181ddc'}
PREVIOUS_152 = {
    "google_broker.py": "03b4842e798889eea6936f2256dd10f369b65810a9a8a10312824d7ca5f48e54",
    "launch.py": "e3a9a66a55c43219ec302bea2b12d45ec3b3fa6fba6b546783b6c42509537500",
    "test_publication.py": "bd349c8acfb465f9ef3bbccb3f88a4218f9bd38051830c57a57e4c30f09719c5",
    "test_youtube_mcp.py": "d3c4eb5d8c2b59e6dc36fc299c41ca2809e1cc689f7c3ea1e1b079d95ce7716e",
    "youtube_mcp.py": "c8fe41ae64e00ee95dfc7c3fbfc1bc0383dfd94a7d705d7fdc94c625176d8f7b",
    "youtube_publication.py": "b52231a326a0312deee7bf71bd146faeda433bd07de2a10476d049981b9d41f6"
}
PREVIOUS_READBACK = {
    "launch.py": "e3a9a66a55c43219ec302bea2b12d45ec3b3fa6fba6b546783b6c42509537500",
    "youtube_mcp.py": "d2c24c4bb780cfebd32b86a67aa817ab920e7f2ce6d07bac3a048d617409464b",
    "google_broker.py": "03b4842e798889eea6936f2256dd10f369b65810a9a8a10312824d7ca5f48e54",
    "youtube_publication.py": "9c3a183c05485abca909139db59486f4c35cc4540fadfb6503b848b430965b47",
    "test_youtube_mcp.py": "f6430bcb5ffa2cf8aa37e2822b0a16c2008dc53f7b1ebbecdb40658485cd6bfa",
    "test_publication.py": "5ae7d6a1fb2a996b12dac5e5ec8c188ed2e4eee575af7eb60f0f2f6a827a715c",
}
PREVIOUS_ASSETS = {
    'launch.py': 'e3a9a66a55c43219ec302bea2b12d45ec3b3fa6fba6b546783b6c42509537500',
    'youtube_mcp.py': '31fb8a5ff6354b4cefc5f82a2f4bf3b4e422ccd7d94aa55d9b8a27afddb50b69',
    'google_broker.py': '03b4842e798889eea6936f2256dd10f369b65810a9a8a10312824d7ca5f48e54',
    'youtube_publication.py': 'f6a76e8b64e601e3fef573689f09be60a20e4c299daff6995c46a641b30f9822',
    'test_publication.py': '6ae7e8e35aaebea22016e5f09107f9dc2fcc6c8f6ba17d5eef319a549609f188',
    'test_youtube_mcp.py': 'd3c4eb5d8c2b59e6dc36fc299c41ca2809e1cc689f7c3ea1e1b079d95ce7716e',
}
PREVIOUS_LOCAL = {**PREVIOUS_ASSETS, 'youtube_publication.py': 'ce9c047a59fb9e41a72221bd7977f8d8802c4350147f799749089093debefda6'}
PREVIOUS_FIELDS = {
    **PREVIOUS_ASSETS,
    'youtube_mcp.py': '38b159189647c1db3ceb492764325a6f5e50380ed1775e32f041251966ce1f2e',
    'youtube_publication.py': '962f2bf4cc2499d2112683517e02c4b99a3f0f7160c1096878ef74c6814f7e29',
    'test_publication.py': '6381aef68c78c20f19208d6300dfa889a9e1c43f96c44adb35b1e71d71432ecc',
}
PREVIOUS_MERGED_FIELDS = {
    **PREVIOUS_ASSETS,
    'youtube_mcp.py': 'a3970adefcd1153e872ea58b9cbf8ed4559df16f988cadb36c196c0a91e54444',
    'youtube_publication.py': '9476b4441a96dbfa22a3650bb44504cad7d471b250b6fcbc56041b1aff5b491c',
    'test_publication.py': '74893e2931fd06424f779029bf63ef6312e6d6c471b6fdb1f8812ee778ee4bac',
}
PREVIOUS = {
    "launch.py": "e3a9a66a55c43219ec302bea2b12d45ec3b3fa6fba6b546783b6c42509537500",
    "youtube_mcp.py": "86e04f5b74bcc2fada22af5ddd69a1c24e0ded6ab009729216811a2edf2fce69",
    "google_broker.py": "03b4842e798889eea6936f2256dd10f369b65810a9a8a10312824d7ca5f48e54",
    "youtube_publication.py": "03875b8a70592a1de9bf62b59603e42a24e32c6b0c3cc217127cceb09a241723",
    "test_youtube_mcp.py": "a3bfdc4c19d43aeaabeb9cc745222790b80206c044bfb420f46bb8fabbb36f28",
    "test_publication.py": "cb0dad1319bf155f0c8127d20555c3929170c5254fa39ae2cf4fbe091b8813d6",
}
PREVIOUS_UPDATE = {
    "launch.py": "e3a9a66a55c43219ec302bea2b12d45ec3b3fa6fba6b546783b6c42509537500",
    "youtube_mcp.py": "dd88c27700431a00d1a743350b652364a80ce59474cb5ede2a38243ee7f3de8c",
    "google_broker.py": "03b4842e798889eea6936f2256dd10f369b65810a9a8a10312824d7ca5f48e54",
    "youtube_publication.py": "2cdb6ca0a0b3297e1072b47bbf6eb504e392a7b930d3021cec1413e1629e6c07",
    "test_youtube_mcp.py": "f6430bcb5ffa2cf8aa37e2822b0a16c2008dc53f7b1ebbecdb40658485cd6bfa",
    "test_publication.py": "3d38f16041b54a7c66324a9b8411fe799012000e0f722c4f89578de59c907116",
}
PREVIOUS_PENDING = {
    "launch.py": "e3a9a66a55c43219ec302bea2b12d45ec3b3fa6fba6b546783b6c42509537500",
    "youtube_mcp.py": "92c128398b5a331d251b9b60b501b66c7eb5b029518352661dd2326965ae7d52",
    "google_broker.py": "03b4842e798889eea6936f2256dd10f369b65810a9a8a10312824d7ca5f48e54",
    "youtube_publication.py": "2d74e79c11e6ace761e9aeab2527638c6026700b28485272d7d662c60d10e9db",
    "test_youtube_mcp.py": "f6430bcb5ffa2cf8aa37e2822b0a16c2008dc53f7b1ebbecdb40658485cd6bfa",
    "test_publication.py": "096995dd2c50f2f60f2140d76533cc7ba17cdef2658dad20473b8453dc069fda",
}
LEGACY = {
    "launch.py": "ed916e4f47e785e56a0333a21998e0465a09d1491676878f49107321e360141d",
    "youtube_mcp.py": "2f17aa6b71e5b6acea915f5ae8bfb35835fb2a7206de5dd1794896975af0ddf4",
    "google_broker.py": "537cbc9f6b3caa8c38c341ec42a6f3d1d06d64e42733047c03ac8f36ba83f98a",
    "youtube_publication.py": "03875b8a70592a1de9bf62b59603e42a24e32c6b0c3cc217127cceb09a241723",
    "test_youtube_mcp.py": "88804c44395721708fff1a88eb38ed2ba3bf6c539183510eddfcb2f7266b9ecf",
    "test_publication.py": "cb0dad1319bf155f0c8127d20555c3929170c5254fa39ae2cf4fbe091b8813d6",
}


class SetupError(Exception):
    pass


def require(value, message):
    if not value:
        raise SetupError(message)


def regular(path, private=False):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid(), "Expected a local file owned by the current user.")
    require(not private or not info.st_mode & 0o077, "Private configuration must be owner-only.")
    return path.read_bytes()


def hashes(root):
    lines = regular(root / "SHA256SUMS").decode().splitlines()
    result = {}
    for line in lines:
        digest, name = line.split("  ", 1)
        require(name in CORE and re.fullmatch(r"[a-f0-9]{64}", digest) and name not in result, "Invalid source manifest.")
        result[name] = digest
    extra = root / 'youtube_collections.py'
    legacy = root != PAYLOAD and set(result) == LEGACY_CORE and not extra.exists() and not extra.is_symlink()
    require(set(result) == CORE or legacy, "Incomplete source manifest.")
    for name, digest in result.items():
        require(hashlib.sha256(regular(root / name)).hexdigest() == digest, "Connector source changed; review it before setup.")
    return result


def safe_directories(path, home):
    require(path.is_relative_to(home) and path != home, "Installation paths must be inside the selected user's home.")
    for directory in (path, *path.parents):
        if directory == home.parent:
            break
        if directory.exists() or directory.is_symlink():
            info = directory.lstat()
            require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid(), "Setup refuses symlinked or differently owned directories.")


def configuration(home):
    path = home / ".codex" / "config.toml"
    safe_directories(path.parent, home)
    raw = regular(path) if path.exists() or path.is_symlink() else b""
    require(len(raw) <= 2 * 1024 * 1024, "Codex configuration is too large to update safely.")
    return path, raw, tomllib.loads(raw.decode())


def install_root(home, config):
    entry = config.get("mcp_servers", {}).get("youtube_local")
    if entry is None:
        root = home / "Library" / "Application Support" / "Adovo YouTube MCP"
        if root.exists():
            require(hashes(root) in (hashes(PAYLOAD), PREVIOUS_110_PREVIEW, PREVIOUS_195, PREVIOUS_194, PREVIOUS_193, PREVIOUS_192, PREVIOUS_191, PREVIOUS_190, PREVIOUS_180, PREVIOUS_APPROVED_REPLIES, PREVIOUS_COMMENT_READ, PREVIOUS_170, PREVIOUS_160, PREVIOUS_153, PREVIOUS_152, PREVIOUS_MERGED_FIELDS, PREVIOUS_LOCAL, PREVIOUS_FIELDS, PREVIOUS_ASSETS, PREVIOUS_READBACK, PREVIOUS_PENDING, PREVIOUS_UPDATE, PREVIOUS, LEGACY), "An unrecognized connector already occupies the installation folder.")
    else:
        require(isinstance(entry, dict), "Existing youtube_local configuration is not a table.")
        args = entry.get("args", [])
        require(isinstance(args, list) and len(args) == 4 and args[:2] == ["-I", "-B"] and args[-1] == "serve" and isinstance(args[2], str),
                "Existing youtube_local registration is unfamiliar; it has not been changed.")
        launch = Path(args[2])
        require(launch.is_absolute() and launch.name == "launch.py", "Expected an absolute reviewed launcher path.")
        root = launch.parent
        safe_directories(root, home)
        require(hashes(root) in (hashes(PAYLOAD), PREVIOUS_110_PREVIEW, PREVIOUS_195, PREVIOUS_194, PREVIOUS_193, PREVIOUS_192, PREVIOUS_191, PREVIOUS_190, PREVIOUS_180, PREVIOUS_APPROVED_REPLIES, PREVIOUS_COMMENT_READ, PREVIOUS_170, PREVIOUS_160, PREVIOUS_153, PREVIOUS_152, PREVIOUS_MERGED_FIELDS, PREVIOUS_LOCAL, PREVIOUS_FIELDS, PREVIOUS_ASSETS, PREVIOUS_READBACK, PREVIOUS_PENDING, PREVIOUS_UPDATE, PREVIOUS, LEGACY), "Existing connector source needs review before updating.")
    safe_directories(root, home)
    return root


def client_configuration(path, private=True):
    value = json.loads(regular(path, private=private)).get("installed", {})
    require(isinstance(value, dict) and re.fullmatch(r"[A-Za-z0-9_-]+\.apps\.googleusercontent\.com", value.get("client_id", "")), "Expected the app's Desktop OAuth configuration.")
    if "client_secret" in value:
        secret = value["client_secret"]
        require(isinstance(secret, str) and 1 <= len(secret) <= 512 and not any(ord(c) < 32 for c in secret), "Invalid optional Desktop OAuth client secret.")
    return {"installed": {key: value[key] for key in ("client_id", "client_secret") if key in value}}


def toml_value(value):
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return json.dumps(value, allow_nan=False)
    if isinstance(value, list):
        return "[" + ", ".join(toml_value(v) for v in value) + "]"
    raise SetupError("Existing MCP settings contain an unsupported value; configuration was not changed.")


def table_text(path, values):
    result = ["[" + ".".join(json.dumps(k) for k in path) + "]"]
    result += [json.dumps(k) + " = " + toml_value(v) for k, v in values.items() if not isinstance(v, dict)]
    for key, value in values.items():
        if isinstance(value, dict):
            result += ["", table_text([*path, key], value)]
    return "\n".join(result)


def edited_config(raw, root, python):
    original = tomllib.loads(raw.decode())
    wanted = deepcopy(original.get("mcp_servers", {}).get("youtube_local", {}))
    wanted.update(command=str(python), args=["-I", "-B", str(root / "launch.py"), "serve"], enabled=True, enabled_tools=TOOLS)
    wanted["startup_timeout_sec"] = max(15, wanted.get("startup_timeout_sec", 15))
    wanted["tool_timeout_sec"] = max(600, wanted.get("tool_timeout_sec", 600))
    kept, target = [], False
    for line in raw.decode().splitlines(keepends=True):
        if re.match(r"^\s*\[", line):
            try:
                header = tomllib.loads(line)
                target = "youtube_local" in header.get("mcp_servers", {})
            except tomllib.TOMLDecodeError:
                target = False
        if not target:
            kept.append(line)
    result = "".join(kept).rstrip() + "\n\n" + table_text(["mcp_servers", "youtube_local"], wanted) + "\n"
    parsed = tomllib.loads(result)
    require(parsed["mcp_servers"].pop("youtube_local") == wanted, "Could not safely serialize MCP settings.")
    expected = deepcopy(original)
    expected.setdefault("mcp_servers", {}).pop("youtube_local", None)
    require(parsed == expected, "Unrelated Codex settings would change; setup stopped without writing configuration.")
    return result.encode()


def write_new(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def install(home, transaction, managed=False, allow_unconfigured=False):
    reviewed = hashes(PAYLOAD)
    path, raw, config = configuration(home)
    root = install_root(home, config)
    private = root / ".private"
    safe_directories(private, home)
    safe_directories(root / "uploads", home)
    for directory in (private, root / "uploads"):
        require(not directory.exists() or not directory.stat().st_mode & 0o077, "Existing private/uploads directories must already be owner-only.")
    client_path = private / "client_secret.json"
    bundled_path = SKILL / "assets" / "google-desktop-client.json"
    bundled_client = client_configuration(bundled_path, private=False) if bundled_path.exists() else None
    if client_path.exists() or client_path.is_symlink():
        existing = client_configuration(client_path)
        require(bundled_client is None or existing["installed"]["client_id"] == bundled_client["installed"]["client_id"], "The existing installation uses another Google app; saved grants were left unchanged.")
    else:
        require(bundled_client is not None or allow_unconfigured, "The release app configuration has not been provisioned. No Google sign-in or local installation was started. Existing installations can reuse their protected configuration.")
    result = edited_config(raw, root, Path(sys.executable).resolve()) if not managed else raw
    if not managed:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    private.mkdir(mode=0o700, exist_ok=True)
    (root / "uploads").mkdir(mode=0o700, exist_ok=True)
    backup = root / ("source-before-setup-" + transaction)
    old_names = [name for name in (*CORE, "SHA256SUMS") if (root / name).exists()]
    if old_names:
        backup.mkdir(mode=0o700)
        for name in old_names:
            write_new(backup / name, regular(root / name))
    pending = root / (".setup-" + transaction)
    pending.mkdir(mode=0o700)
    try:
        for name in (*sorted(CORE), "SHA256SUMS"):
            write_new(pending / name, regular(PAYLOAD / name))
        require(hashes(pending) == reviewed, "Staged source verification failed.")
        for name in (*sorted(CORE), "SHA256SUMS"):
            os.replace(pending / name, root / name)
        if not client_path.exists() and bundled_client is not None:
            write_new(client_path, json.dumps(bundled_client).encode())
        require(managed or configuration(home)[1] == raw, "Codex settings changed during setup; registration was not overwritten. Retry setup.")
        if result != raw:
            temporary = path.parent / (".youtube-mcp-" + transaction + ".tmp")
            write_new(temporary, result)
            if raw:
                write_new(path.parent / ("config.toml.youtube-backup-" + transaction), raw)
            os.replace(temporary, path)
    except BaseException:
        for name in old_names:
            os.replace(backup / name, root / name)
        extra = root / 'youtube_collections.py'
        if extra.name not in old_names and not (pending / extra.name).exists() and extra.is_file() and not extra.is_symlink():
            if extra.read_bytes() == regular(PAYLOAD / extra.name):
                extra.unlink()
        raise
    finally:
        shutil.rmtree(pending)
    return {"installed": True, "connector": str(root), "codex_registered": not managed, "registration_managed_by_plugin": managed,
            "google_sign_in_started": False, "next": "Ask to connect a YouTube account when ready. Choose View & Analytics or Publish & Manage, then Add another channel or Done in this chat. Channel connections do not require restarting Codex."}


def install_profile(home, root, transaction, temporary, managed=False):
    def sub(path):
        return "(subpath " + json.dumps(str(path)) + ")"
    def literal(path):
        return "(literal " + json.dumps(str(path)) + ")"
    config = home / ".codex"
    reads = [Path(p) for p in ("/System", "/Library", "/usr", "/bin", "/sbin", "/dev", "/private/etc")]
    reads += [SKILL, Path(sys.base_prefix).resolve(), root, temporary] + ([] if managed else [config])
    writes = [sub(root), sub(temporary)] + ([] if managed else [literal(config), literal(config / "config.toml"),
              literal(config / (".youtube-mcp-" + transaction + ".tmp")),
              literal(config / ("config.toml.youtube-backup-" + transaction))])
    writes += [literal(p) for p in root.parents if p != home and p.is_relative_to(home)]
    return "\n".join(["(version 1)", "(deny default)", "(deny network*)", "(allow sysctl-read mach-lookup ipc-posix-shm)",
                      "(allow file-read-metadata file-test-existence)", '(allow file-read* (literal "/"))',
                      "(allow file-read* file-map-executable " + " ".join(sub(p) for p in reads) + ")",
                      "(allow file-read* " + literal(config / "config.toml") + ")" if managed else "",
                      "(allow file-write* " + " ".join(writes) + ")",
                      "(allow process-exec " + literal(Path(sys.executable).resolve()) + ")"])


def rpc(root, calls, offline=True):
    requests = [{"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}]
    requests += [{"jsonrpc": "2.0", "id": i + 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}} for i, (name, arguments) in enumerate(calls)]
    args = [sys.executable, "-I", "-B", str(root / "launch.py"), "serve"] + (["--offline"] if offline else [])
    result = subprocess.run(args, input="".join(json.dumps(r) + "\n" for r in requests), text=True,
                            capture_output=True, timeout=90, env={"PATH": "/usr/bin:/bin"})
    require(result.returncode == 0, "The contained MCP could not start. Check source integrity and local configuration.")
    rows = [json.loads(line) for line in result.stdout.splitlines()]
    require(len(rows) == len(requests), "Unexpected MCP response.")
    output = {"server": rows[0]["result"]["serverInfo"], "results": []}
    for row in rows[1:]:
        value = row["result"]
        require(not value.get("isError"), value["content"][0]["text"] if value.get("isError") else "")
        output["results"].append(json.loads(value["content"][0]["text"]))
    return output


def serve_settings(home, root):
    spec = importlib.util.spec_from_file_location('native_settings_mcp', SKILL / 'scripts/settings_mcp.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    try:
        module.run(home, root)
    except module.local.ManagerError as error:
        raise SetupError(str(error)) from None
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["plan", "install", "connections", "check", "connect", "serve", "manage"])
    parser.add_argument("--home", type=Path, default=Path.home(), help="Isolated home for acceptance tests; otherwise the current user's home.")
    parser.add_argument("--allow-google", action="store_true")
    parser.add_argument("--publishing", action="store_true")
    parser.add_argument("--channel-id")
    parser.add_argument("--worker", help=argparse.SUPPRESS)
    parser.add_argument("--plugin-managed", action="store_true")
    parser.add_argument("--allow-unconfigured", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--no-browser", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--control-fd", type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()
    require(sys.platform == "darwin" and sys.version_info >= (3, 11), "This build requires macOS and Python 3.11+ available to Codex.")
    require(not args.publishing or args.action == "connect", "Publishing consent is available only through an explicit connection request.")
    require(args.action == 'manage' or not args.no_browser and args.control_fd is None, 'Manager controls are available only for manage.')
    home = args.home.absolute()
    require(home.exists() and not home.is_symlink() and home.stat().st_uid == os.getuid(), "Use a local home or test directory owned by the current user.")
    hashes(PAYLOAD)
    managed = args.plugin_managed or any((SKILL.parent.parent / name).is_file() for name in ('plugin.json', '.codex-plugin/plugin.json'))
    path, raw, config = configuration(home)
    root = install_root(home, config)
    if args.action == "plan":
        print(json.dumps({"installed": (root / "launch.py").exists(), "connector": str(root), "codex_config": str(path),
                          "requires_update": not (root / "launch.py").exists() or hashes(root) != hashes(PAYLOAD),
                          "google_sign_in_started": False, "bundled_app_configuration": (SKILL / "assets" / "google-desktop-client.json").is_file()}))
    elif args.action in ("install", "serve"):
        require(args.action != "serve" or managed, "MCP bootstrap must be managed by the plugin.")
        if args.action == "serve" and (root / "launch.py").is_file() and hashes(root) == hashes(PAYLOAD) and \
                ((root / ".private/client_secret.json").exists() or not (SKILL / "assets/google-desktop-client.json").exists()):
            return serve_settings(home, root)
        if args.worker:
            require(re.fullmatch(r"[a-f0-9]{24}", args.worker), "Invalid setup transaction.")
            print(json.dumps(install(home, args.worker, managed, args.allow_unconfigured)))
        else:
            token = secrets.token_hex(12)
            with tempfile.TemporaryDirectory(prefix="youtube-setup-") as scratch:
                command = ["/usr/bin/sandbox-exec", "-p", install_profile(home, root, token, Path(scratch).resolve(), managed),
                           sys.executable, "-I", "-B", str(Path(__file__).resolve()), "install", "--home", str(home), "--worker", token]
                if managed:
                    command.append("--plugin-managed")
                if args.action == "serve" or args.allow_unconfigured:
                    command.append("--allow-unconfigured")
                result = subprocess.run(command, capture_output=args.action == "serve", env={"PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8", "TMPDIR": scratch})
                if args.action == "install":
                    return result.returncode
                require(result.returncode == 0, "The plugin's local server preparation failed safely.")
            return serve_settings(home, root)
    else:
        require((root / "launch.py").is_file(), "Install the local connector before connecting an account.")
        if args.action == 'manage':
            require(hashes(root) == hashes(PAYLOAD), 'Update the connector before opening the channel manager.')
            spec = importlib.util.spec_from_file_location('adovo_channel_manager', SKILL / 'scripts/channel_manager.py')
            manager = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(manager)
            try:
                manager.run(home, root, open_window=not args.no_browser, control_fd=args.control_fd)
            except manager.ManagerError as error:
                raise SetupError(str(error)) from None
        elif args.action == "connect":
            require(args.allow_google, "Connect requires an explicit user request and --allow-google. Setup never starts sign-in.")
            require(hashes(root) == hashes(PAYLOAD), "Update the local connector before using chat-based connection setup.")
            command = [sys.executable, "-I", "-B", str(root / "launch.py"), "authorize", "--allow-google", "--json-events"]
            if args.publishing:
                command.append("--publishing")
            os.execve(sys.executable, command, {"PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8"})
        elif args.action == "connections":
            print(json.dumps(rpc(root, [("list_connections", {})])))
        else:
            require(args.allow_google and args.channel_id and re.fullmatch(r"UC[A-Za-z0-9_-]{22}", args.channel_id), "Check requires a selected channel and permission for Google API reads.")
            print(json.dumps(rpc(root, [("get_channel", {"channel_id": args.channel_id})], offline=False)))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SetupError as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr if "serve" in sys.argv else sys.stdout)
        sys.exit(1)
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        print(json.dumps({"error": "YouTube setup could not complete safely. Existing account tokens were preserved. Check source hashes, path ownership, OAuth configuration and Codex settings."}), file=sys.stderr if "serve" in sys.argv else sys.stdout)
        sys.exit(1)
