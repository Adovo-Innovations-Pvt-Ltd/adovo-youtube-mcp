"""Reviewed publication plans and fixed YouTube upload operations; standard library only.

Publication patterns informed by youtube-kit 0.8.0 (MIT), copyright Eugene Kosharnyi.
Its unchanged license and selected source are preserved under upstream/.
"""
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
import fcntl
import importlib.util
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import struct
import time
import zlib
from urllib.parse import parse_qs, urlencode, urlsplit

_collection_spec = importlib.util.spec_from_file_location('youtube_collections', Path(__file__).with_name('youtube_collections.py'))
COL = importlib.util.module_from_spec(_collection_spec)
_collection_spec.loader.exec_module(COL)

PUBLISH_SCOPE = 'https://www.googleapis.com/auth/youtube.force-ssl'
CHUNK_BYTES = 8 * 1024 * 1024
VIDEO_ID = re.compile(r'[A-Za-z0-9_-]{11}\Z')
CAPTION_ID = re.compile(r'[A-Za-z0-9_-]{1,200}\Z')
ASSET_NAME = re.compile(r'[A-Za-z0-9_-][A-Za-z0-9_.-]{0,180}\Z')
LANGUAGE = re.compile(r'[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*\Z')
CHANNEL_ID = re.compile(r'UC[A-Za-z0-9_-]{22}\Z')
COMMENT_ID = re.compile(r'[A-Za-z0-9_-][A-Za-z0-9_.-]{0,199}\Z')
BRANDING_FIELDS = {'description', 'keywords', 'country', 'defaultLanguage',
                   'trackingAnalyticsAccountId', 'unsubscribedTrailer'}
BRANDING_PARTS = 'id,snippet,brandingSettings,status,localizations'
STATUS_FIELDS = {'privacyStatus', 'license', 'embeddable', 'publicStatsViewable',
                 'selfDeclaredMadeForKids', 'containsSyntheticMedia'}
SNIPPET_FIELDS = {'title', 'description', 'tags', 'categoryId', 'defaultLanguage', 'defaultAudioLanguage'}
EDIT_FIELDS = {
    'title': ('snippet', 'title'), 'description': ('snippet', 'description'), 'tags': ('snippet', 'tags'),
    'category_id': ('snippet', 'categoryId'), 'language': ('snippet', 'defaultLanguage'),
    'audio_language': ('snippet', 'defaultAudioLanguage'), 'privacy': ('status', 'privacyStatus'),
    'publish_at': ('status', 'publishAt'), 'license': ('status', 'license'), 'embeddable': ('status', 'embeddable'),
    'public_stats_viewable': ('status', 'publicStatsViewable'), 'made_for_kids': ('status', 'selfDeclaredMadeForKids'),
    'synthetic_media': ('status', 'containsSyntheticMedia'),
    'paid_promotion': ('paidProductPlacementDetails', 'hasPaidProductPlacement'),
    'recording_date': ('recordingDetails', 'recordingDate'), 'localizations': ('localizations', None),
}


class PublicationError(Exception):
    pass


VIDEO_WRITE_BLOCKS = {
    'title_test_active': 'YouTube rejected the video metadata update because a title A/B test (Test & Compare) is active.',
    'thumbnail_forbidden': 'YouTube rejected the thumbnail update. An active thumbnail A/B test is one possible cause; channel access or video eligibility can also cause this error. The error does not identify which cause applies.',
}


def video_write_block(code, video_id):
    require(isinstance(code, str) and code in VIDEO_WRITE_BLOCKS and isinstance(video_id, str) and VIDEO_ID.fullmatch(video_id),
            'Invalid video write rejection.')
    return {'phase': 'blocked', 'reason_code': code, 'message': VIDEO_WRITE_BLOCKS[code],
            'studio_url': 'https://studio.youtube.com/video/' + video_id + '/edit',
            'write_rejected': True, 'retryable': False,
            'next': 'Open the selected channel and video in YouTube Studio, then Analytics > Reach > Manage test. Let an active test finish, or explicitly stop it in Studio. If no test is active, check channel access and video eligibility. Review the video before preparing and approving another update. This plan will not resend the write; reconnecting is not required just to inspect the test.'}


class VideoWriteBlocked(PublicationError):
    def __init__(self, code, video_id):
        self.code = code
        self.result = video_write_block(code, video_id)
        super().__init__(self.result['message'] + ' ' + self.result['next'] + ' ' + self.result['studio_url'])


def video_block_applies(code, operation, args):
    if code == 'thumbnail_forbidden':
        return operation == 'thumbnail'
    if code == 'title_test_active':
        return operation == 'update_snippet' or operation == 'update_metadata' and 'snippet' in args.get('metadata', {})
    return False


def video_error_code(operation, args, status, body):
    if status not in (400, 403) or len(body) > 64 * 1024:
        return None
    try:
        error = json.loads(body).get('error')
    except (ValueError, AttributeError, RecursionError):
        return None
    if not isinstance(error, dict):
        return None
    reasons = set()
    for field in ('errors', 'details'):
        rows = error.get(field, [])
        if not isinstance(rows, list):
            continue
        for row in rows[:50]:
            if not isinstance(row, dict) or field == 'details' and row.get('@type') != 'type.googleapis.com/google.rpc.ErrorInfo':
                continue
            reason = row.get('reason')
            if isinstance(reason, str):
                reasons.add(reason)
    code = None
    if status == 400 and 'UPDATE_TITLE_NOT_ALLOWED_DURING_TEST_AND_COMPARE' in reasons:
        code = 'title_test_active'
    elif status == 403 and 'forbidden' in reasons:
        code = 'thumbnail_forbidden'
    return code if video_block_applies(code, operation, args) else None


def require(condition, message):
    if not condition:
        raise PublicationError(message)


def timestamp(value, *, future=False):
    require(isinstance(value, str) and len(value) <= 40, 'Use an ISO 8601 timestamp with an explicit timezone.')
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        raise PublicationError('Use an ISO 8601 timestamp with an explicit timezone.') from None
    require(parsed.tzinfo is not None, 'Publication time needs an explicit timezone offset.')
    require(not future or parsed > datetime.now(timezone.utc), 'Publication time is in the past. The video remains private.')
    return parsed.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z')


def text(value, maximum, label, *, required=False, byte_limit=False):
    require(isinstance(value, str) and (not required or bool(value.strip())), 'Invalid ' + label + '.')
    require((len(value.encode('utf-8')) if byte_limit else len(value)) <= maximum, label + ' exceeds the YouTube limit.')
    require('\x00' not in value, 'Invalid ' + label + '.')
    return value


def same_snippet_value(key, actual, expected):
    if actual == expected:
        return True
    return (key == 'description' and isinstance(actual, str) and isinstance(expected, str)
            and expected.endswith('\n') and not expected.endswith('\n\n')
            and actual == expected[:-1])


def reply_text(value):
    text(value, 10000, 'reply text', required=True)
    require(not any(ord(c) < 32 and c not in '\n\t' or ord(c) == 127 for c in value),
            'Reply text cannot contain control characters other than newlines and tabs.')
    try:
        value.encode('utf-8')
    except UnicodeEncodeError:
        raise PublicationError('Reply text must contain valid Unicode.') from None
    return value


def reply_snapshot(channel_id, video_id, thread_id, identity, video, thread):
    require(identity.get('id') == channel_id and video.get('video_id') == video_id and
            thread.get('id') == thread_id, 'Reply target identity could not be verified.')
    snippet = thread.get('snippet', {})
    parent = snippet.get('topLevelComment', {})
    original = parent.get('snippet', {})
    require(snippet.get('channelId') == channel_id and snippet.get('videoId') == video_id and
            isinstance(parent.get('id'), str) and COMMENT_ID.fullmatch(parent['id']) and
            not original.get('parentId'), 'The parent comment does not belong to this channel/video/thread.')
    require(snippet.get('canReply') is True, 'YouTube does not allow replies to this thread. Inspect it in Studio; no comment was posted.')
    require(original.get('moderationStatus') in (None, 'published'), 'Only published comment threads can receive replies through this tool.')
    require(isinstance(original.get('textDisplay'), str), 'The original comment text is unavailable.')
    author = original.get('authorChannelId', {})
    return {'channel_id': channel_id, 'channel_title': identity.get('snippet', {}).get('title', ''),
            'video_id': video_id, 'video_title': video.get('title', ''), 'thread_id': thread_id,
            'parent_comment': {'comment_id': parent['id'], 'text': original['textDisplay'],
                'author': original.get('authorDisplayName'),
                'author_channel_id': author.get('value') if isinstance(author, dict) else None,
                'published_at': original.get('publishedAt'), 'updated_at': original.get('updatedAt')}}


def content_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def validate_metadata(body, *, initial=True):
    require(isinstance(body, dict) and not set(body) - {'snippet', 'status', 'paidProductPlacementDetails', 'localizations', 'recordingDetails'}, 'Unsupported video metadata part.')
    snippet, status = body.get('snippet'), body.get('status')
    require(isinstance(snippet, dict) and not set(snippet) - SNIPPET_FIELDS, 'Unsupported snippet field.')
    text(snippet.get('title'), 100, 'title', required=True)
    require(not any(c in snippet['title'] for c in '<>'), 'Titles cannot contain angle brackets.')
    text(snippet.get('description', ''), 5000, 'description', byte_limit=True)
    require(isinstance(snippet.get('categoryId'), str) and re.fullmatch(r'[0-9]{1,4}', snippet['categoryId']), 'Specify a valid video category ID.')
    tags = snippet.get('tags', [])
    require(isinstance(tags, list) and all(isinstance(t, str) and t.strip() and '\x00' not in t for t in tags), 'Invalid tags.')
    require(sum(len(t) + (2 if ' ' in t else 0) for t in tags) + max(0, len(tags) - 1) <= 500, 'Tags exceed YouTube\'s 500-character combined limit.')
    for key in ('defaultLanguage', 'defaultAudioLanguage'):
        require(key not in snippet or isinstance(snippet[key], str) and LANGUAGE.fullmatch(snippet[key]), 'Invalid video language.')
    validate_status(status, schedule=False)
    require(not initial or status['privacyStatus'] == 'private', 'Initial uploads must remain private until all publication assets are ready.')
    paid = body.get('paidProductPlacementDetails', {})
    require(isinstance(paid, dict) and not set(paid) - {'hasPaidProductPlacement'} and all(type(v) is bool for v in paid.values()), 'Invalid paid-promotion declaration.')
    localizations = body.get('localizations', {})
    require(isinstance(localizations, dict) and len(localizations) <= 50, 'Invalid localizations.')
    for language, values in localizations.items():
        require(isinstance(language, str) and LANGUAGE.fullmatch(language) and isinstance(values, dict) and set(values) == {'title', 'description'}, 'Invalid localized metadata.')
        text(values['title'], 100, 'localized title', required=True)
        require(not any(c in values['title'] for c in '<>'), 'Localized titles cannot contain angle brackets.')
        text(values['description'], 5000, 'localized description', byte_limit=True)
    require(not localizations or snippet.get('defaultLanguage'), 'Localized metadata requires the default language.')
    recording = body.get('recordingDetails', {})
    require(isinstance(recording, dict) and not set(recording) - {'recordingDate'}, 'Invalid recording metadata.')
    if recording:
        timestamp(recording['recordingDate'])


def validate_status(status, *, schedule=True):
    require(isinstance(status, dict) and not set(status) - STATUS_FIELDS - ({'publishAt'} if schedule else set()), 'Unsupported video status field.')
    require(status.get('privacyStatus') in ('private', 'unlisted', 'public'), 'Choose private, unlisted or public visibility.')
    require(status.get('license', 'youtube') in ('youtube', 'creativeCommon'), 'Invalid video license.')
    require(all(type(v) is bool for k, v in status.items() if k not in ('privacyStatus', 'license', 'publishAt')), 'Invalid video disclosure or visibility setting.')
    if 'publishAt' in status:
        require(status['privacyStatus'] == 'private', 'Scheduled videos must be private.')
        timestamp(status['publishAt'], future=True)


def banner_dimensions(data):
    width = height = 0
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        require(len(data) >= 33 and data[8:16] == b'\x00\x00\x00\rIHDR', 'Invalid PNG banner header.')
        require(zlib.crc32(data[12:29]) == int.from_bytes(data[29:33], 'big'), 'Invalid PNG banner header checksum.')
        width, height = struct.unpack('>II', data[16:24])
    elif data.startswith(b'\xff\xd8'):
        offset = 2
        while offset < len(data):
            require(data[offset] == 255, 'Invalid JPEG banner header.')
            while offset < len(data) and data[offset] == 255:
                offset += 1
            require(offset < len(data), 'Incomplete JPEG banner header.')
            marker = data[offset]
            offset += 1
            if marker in (0x01, *range(0xD0, 0xD9)):
                continue
            require(marker not in (0xD9, 0xDA) and offset + 2 <= len(data), 'JPEG banner dimensions are unavailable.')
            length = int.from_bytes(data[offset:offset + 2], 'big')
            require(length >= 2 and offset + length <= len(data), 'Incomplete JPEG banner segment.')
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                require(length >= 8, 'Invalid JPEG banner dimensions.')
                height, width = struct.unpack('>HH', data[offset + 3:offset + 7])
                break
            offset += length
    require(width >= 2048 and height >= 1152 and width * 9 == height * 16,
            'Banners need a JPEG or PNG header with a 16:9 image of at least 2048 × 1152 pixels.')
    return {'width': width, 'height': height}


def branding_snapshot(channel):
    branding = channel.get('brandingSettings', {})
    fields = branding.get('channel', {})
    require(isinstance(fields, dict) and not set(fields) - BRANDING_FIELDS - {'title'},
            'Unrecognized channel branding fields require review before updating.')
    return {'title': channel.get('snippet', {}).get('title', ''),
            'channel': {key: deepcopy(value) for key, value in fields.items() if key in BRANDING_FIELDS},
            'banner_url': branding.get('image', {}).get('bannerExternalUrl', ''),
            'status': deepcopy(channel.get('status', {})),
            'localizations': deepcopy(channel.get('localizations', {}))}


def same_branding(actual, expected, *, without_banner=False):
    def normalized(value):
        value = deepcopy(value)
        value['channel'].setdefault('description', '')
        value['channel'].setdefault('defaultLanguage', 'en')
        if without_banner:
            value.pop('banner_url', None)
        return value
    return normalized(actual) == normalized(expected)


def banner_key(url):
    require(isinstance(url, str) and 0 < len(url) <= 8192, 'YouTube did not return a usable banner URL.')
    parsed = urlsplit(url)
    require(parsed.scheme == 'https' and not parsed.username and not parsed.password and
            parsed.port in (None, 443) and not parsed.fragment and
            any((parsed.hostname or '').endswith('.' + host) for host in ('googleusercontent.com', 'ggpht.com')),
            'YouTube returned an unrecognized banner URL; inspect the channel before continuing.')
    return re.split(r'=(?:w|s)\d', parsed.path, maxsplit=1)[0]


def asset(uploads, name, *, kind, expected=None, full_hash=True):
    require(isinstance(name, str) and ASSET_NAME.fullmatch(name) and not name.startswith('.') and '..' not in name, 'Use a staged asset filename, without directories.')
    require(not uploads.is_symlink() and uploads.is_dir() and stat.S_IMODE(uploads.stat().st_mode) == 0o700, 'The uploads directory must be local and owner-only (700).')
    try:
        fd = os.open(uploads / name, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        raise PublicationError('The staged asset is missing or cannot be opened safely: ' + name) from None
    with os.fdopen(fd, 'rb') as handle:
        info = os.fstat(handle.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077, 'Staged assets must be regular owner-only files (600).')
        extension = Path(name).suffix.lower()
        if kind == 'video':
            require(extension in ('.mp4', '.mov', '.webm', '.mkv', '.m4v') and 0 < info.st_size <= 256 * 1024**3, 'Use a non-empty supported video file, at most 256 GB.')
            mime = 'application/octet-stream'
        elif kind in ('thumbnail', 'banner'):
            signature = handle.read(12)
            mime = 'image/png' if signature.startswith(b'\x89PNG\r\n\x1a\n') else 'image/jpeg' if signature.startswith(b'\xff\xd8\xff') else None
            limit = 6 * 1024**2 if kind == 'banner' else 50 * 1024**2
            require(mime and info.st_size <= limit, 'Use a JPEG or PNG image within the allowed size limit.')
            if kind == 'banner':
                handle.seek(0)
                banner_dimensions(handle.read())
        else:
            require(extension in ('.srt', '.vtt') and 0 < info.st_size <= 100 * 1024**2, 'Captions need a timed SRT or VTT file, at most 100 MB. Untimed transcript auto-sync is unavailable.')
            try:
                caption = handle.read().decode('utf-8-sig')
            except UnicodeDecodeError:
                raise PublicationError('Caption files must use UTF-8.') from None
            require(re.search(r'\d{1,2}:\d{2}(?::\d{2})?[,.]\d{3}\s+-->\s+\d{1,2}:\d{2}(?::\d{2})?[,.]\d{3}', caption), 'The caption file has no timed cues. Supply timed SRT or VTT.')
            mime = 'application/octet-stream'
        result = {'name': name, 'size': info.st_size, 'mtime_ns': info.st_mtime_ns, 'inode': info.st_ino, 'mime': mime}
        if full_hash:
            handle.seek(0)
            digest = hashlib.sha256()
            while chunk := handle.read(1024 * 1024):
                digest.update(chunk)
            result['sha256'] = digest.hexdigest()
        require((info.st_size, info.st_mtime_ns, info.st_ino) == (os.fstat(handle.fileno()).st_size, os.fstat(handle.fileno()).st_mtime_ns, os.fstat(handle.fileno()).st_ino), 'Asset changed during review.')
    if expected:
        require(all(result[k] == expected.get(k) for k in result), 'A staged asset changed after review. Prepare the publication again.')
        result['sha256'] = expected['sha256']
    return result


def metadata_from_manifest(manifest):
    allowed = {'publication_id', 'video', 'thumbnail', 'captions', 'title', 'description', 'tags', 'hashtags', 'category_id',
               'language', 'audio_language', 'privacy', 'publish_at', 'made_for_kids', 'paid_promotion', 'synthetic_media',
               'notify_subscribers', 'license', 'embeddable', 'public_stats_viewable', 'recording_date', 'localizations', 'playlists'}
    require(isinstance(manifest, dict) and not set(manifest) - allowed, 'Unsupported publication field; no fields are silently discarded.')
    for field in ('publication_id', 'video', 'title', 'category_id', 'privacy', 'made_for_kids', 'paid_promotion', 'synthetic_media'):
        require(field in manifest, 'The publication manifest needs ' + field + '.')
    require(isinstance(manifest['publication_id'], str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,99}', manifest['publication_id']), 'Use a stable publication_id for this channel and content item.')
    description = text(manifest.get('description', ''), 5000, 'description', byte_limit=True)
    hashtags = manifest.get('hashtags', [])
    require(isinstance(hashtags, list) and all(isinstance(h, str) and re.fullmatch(r'#?[^\s#<>]+', h) for h in hashtags), 'Invalid hashtags.')
    extras = ['#' + h.lstrip('#') for h in hashtags if '#' + h.lstrip('#') not in description.split()]
    if extras:
        description = description.rstrip() + '\n\n' + ' '.join(extras)
    snippet = {'title': manifest['title'], 'description': description, 'tags': manifest.get('tags', []), 'categoryId': manifest['category_id']}
    for source, target in (('language', 'defaultLanguage'), ('audio_language', 'defaultAudioLanguage')):
        if source in manifest:
            snippet[target] = manifest[source]
    status = {'privacyStatus': manifest['privacy'], 'selfDeclaredMadeForKids': manifest['made_for_kids'],
              'containsSyntheticMedia': manifest['synthetic_media'], 'license': manifest.get('license', 'youtube'),
              'embeddable': manifest.get('embeddable', True), 'publicStatsViewable': manifest.get('public_stats_viewable', True)}
    if manifest.get('publish_at'):
        status['publishAt'] = timestamp(manifest['publish_at'], future=True)
    validate_status(status)
    require(type(manifest['paid_promotion']) is bool and type(manifest.get('notify_subscribers', False)) is bool, 'Specify boolean paid-promotion and notification settings.')
    body = {'snippet': snippet, 'status': {k: v for k, v in status.items() if k != 'publishAt'} | {'privacyStatus': 'private'},
            'paidProductPlacementDetails': {'hasPaidProductPlacement': manifest['paid_promotion']}}
    if manifest.get('localizations'):
        body['localizations'] = manifest['localizations']
    if manifest.get('recording_date'):
        body['recordingDetails'] = {'recordingDate': timestamp(manifest['recording_date'])}
    validate_metadata(body)
    return body, status


def update_snapshot(video):
    snippet = {key: value for key, value in video.get('snippet', {}).items() if key in SNIPPET_FIELDS}
    snippet.setdefault('description', '')
    snippet.setdefault('tags', [])
    validate_metadata({'snippet': snippet, 'status': {'privacyStatus': 'private'}})
    status = {key: value for key, value in video.get('status', {}).items() if key in STATUS_FIELDS | {'publishAt'}}
    return {'snippet': snippet, 'status': status}


def same_update_snapshot(actual, expected, *, allow_audio_default=False):
    def normalized(value):
        return {**value, 'snippet': {**value['snippet'], 'tags': sorted(value['snippet'].get('tags', []))}}
    actual, expected = normalized(actual), normalized(expected)
    if allow_audio_default and 'defaultAudioLanguage' not in expected['snippet']:
        actual['snippet'].pop('defaultAudioLanguage', None)
    return actual == expected


def metadata_snapshot(video):
    result = update_snapshot(video)
    # Google omits this disclosure from reads; only an acknowledged write can verify it.
    result['status'].pop('containsSyntheticMedia', None)
    if result['status'].get('publishAt'):
        result['status']['publishAt'] = timestamp(result['status']['publishAt'])
    result['paidProductPlacementDetails'] = {'hasPaidProductPlacement': video.get('paidProductPlacementDetails', {}).get('hasPaidProductPlacement', False)}
    result['localizations'] = deepcopy(video.get('localizations', {}))
    recording = video.get('recordingDetails', {})
    result['recordingDetails'] = {'recordingDate': timestamp(recording['recordingDate'])} if recording.get('recordingDate') else {}
    return result


def validate_edit_parts(metadata):
    require(isinstance(metadata, dict) and bool(metadata) and not set(metadata) - set(part for part, _ in EDIT_FIELDS.values()), 'Unsupported existing-video metadata part.')
    validation = {'snippet': metadata.get('snippet', {'title': 'Validation', 'categoryId': '22', 'defaultLanguage': 'en'}),
                  'status': {'privacyStatus': 'private'},
                  **{key: value for key, value in metadata.items() if key not in ('snippet', 'status')}}
    validate_metadata(validation)
    if 'status' in metadata:
        require(isinstance(metadata['status'], dict) and {'privacyStatus', 'license', 'embeddable', 'publicStatsViewable'} <= set(metadata['status']), 'Status updates must preserve the current privacy, license, embedding and statistics settings.')
        validate_status(metadata['status'])


def same_metadata_snapshot(actual, expected, *, allow_audio_default=False):
    actual, expected = deepcopy(actual), deepcopy(expected)
    for value in (actual, expected):
        language = value['snippet'].get('defaultLanguage')
        alias = {key: value['snippet'][key] for key in ('title', 'description')}
        if language and value['localizations'].get(language) == alias:
            value['localizations'].pop(language)
    actual['status'].pop('containsSyntheticMedia', None)
    expected['status'].pop('containsSyntheticMedia', None)
    if expected['status'].get('publishAt') and actual['status'].get('privacyStatus') == 'public':
        due = datetime.fromisoformat(expected['status']['publishAt'].replace('Z', '+00:00')) <= datetime.now(timezone.utc)
        if due:
            expected['status'].update(privacyStatus='public')
            expected['status'].pop('publishAt')
    return same_update_snapshot(actual, expected, allow_audio_default=allow_audio_default)


def caption_digest(value):
    """Compare timed text across SRT/VTT conversion, excluding presentation settings."""
    require(isinstance(value, str) and len(value.encode('utf-8')) <= 8 * 1024**2, 'Caption verification supports UTF-8 text up to 8 MB.')
    cues = []
    pattern = r'(?:(\d{1,3}):)?(\d{2}):(\d{2})[,.](\d{3})'
    for block in re.split(r'\n\s*\n', value.lstrip('\ufeff').replace('\r\n', '\n').replace('\r', '\n').strip()):
        lines = block.splitlines()
        indexes = [i for i, line in enumerate(lines) if '-->' in line]
        if not indexes:
            require(block.startswith(('WEBVTT', 'NOTE', 'STYLE', 'REGION')), 'Unrecognized caption block.')
            continue
        require(len(indexes) == 1 and indexes[0] <= 1, 'Invalid timed caption block.')
        index = indexes[0]
        match = re.fullmatch(pattern + r'\s+-->\s+' + pattern + r'(?:[ \t]+[^\n]*)?', lines[index].strip())
        require(match is not None and index + 1 < len(lines), 'Invalid caption timing or empty cue.')
        values = [int(v or 0) for v in match.groups()]
        require(all(values[i] < 60 for i in (1, 2, 5, 6)), 'Invalid caption minutes or seconds.')
        start = ((values[0] * 60 + values[1]) * 60 + values[2]) * 1000 + values[3]
        end = ((values[4] * 60 + values[5]) * 60 + values[6]) * 1000 + values[7]
        require(start < end, 'Caption cues must have positive duration.')
        cues.append([start, end, '\n'.join(line.rstrip() for line in lines[index + 1:])])
    require(bool(cues), 'The caption file has no timed cues.')
    return hashlib.sha256(json.dumps(cues, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def caption_snapshot(track):
    fields = {'videoId', 'trackKind', 'language', 'name', 'audioTrackType', 'isCC', 'isLarge', 'isEasyReader', 'isDraft'}
    return {key: value for key, value in track.get('snippet', {}).items() if key in fields}


class Publisher:
    def __init__(self, youtube, private, uploads, read, write):
        self.youtube, self.private, self.uploads, self.read, self.write = youtube, private, uploads, read, write

    def paths(self, plan_id):
        require(isinstance(plan_id, str) and re.fullmatch(r'[a-f0-9]{64}', plan_id), 'Invalid publication plan ID.')
        return self.private / ('pubplan-' + plan_id + '.json'), self.private / ('pubstate-' + plan_id + '.json')

    @contextmanager
    def locked(self, plan_id):
        self.paths(plan_id)
        fd = os.open(self.private / ('publock-' + plan_id), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            info = os.fstat(fd)
            require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077, 'Invalid publication lock.')
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise PublicationError('This publication is already being advanced in another process.') from None
            yield
        finally:
            os.close(fd)

    def prepare(self, channel_id, manifest_file):
        require(isinstance(manifest_file, str) and ASSET_NAME.fullmatch(manifest_file) and manifest_file.endswith('.json') and '..' not in manifest_file and not manifest_file.startswith('.'), 'Use a manifest filename in the local uploads directory.')
        require(not self.uploads.is_symlink(), 'The uploads directory cannot be a symlink.')
        fd = os.open(self.uploads / manifest_file, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd) as handle:
            info = os.fstat(handle.fileno())
            require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077 and info.st_size <= 128 * 1024, 'Manifest must be an owner-only JSON file, at most 128 KB.')
            manifest = json.load(handle)
        body, status = metadata_from_manifest(manifest)
        identity = self.youtube.channel(channel_id)
        video = asset(self.uploads, manifest['video'], kind='video')
        thumbnail = asset(self.uploads, manifest['thumbnail'], kind='thumbnail') if manifest.get('thumbnail') else None
        captions = manifest.get('captions', [])
        require(isinstance(captions, list) and len(captions) <= 50, 'Invalid caption tracks.')
        tracks, names = [], set()
        for track in captions:
            require(isinstance(track, dict) and not set(track) - {'file', 'language', 'name', 'draft'} and isinstance(track.get('language'), str) and LANGUAGE.fullmatch(track['language']), 'Invalid caption track metadata.')
            name = text(track.get('name', ''), 150, 'caption name')
            require(type(track.get('draft', False)) is bool, 'Invalid caption draft flag.')
            require((track['language'], name) not in names, 'Caption language/name pairs must be unique.')
            names.add((track['language'], name))
            tracks.append({'file': asset(self.uploads, track.get('file'), kind='caption'), 'language': track['language'], 'name': name, 'is_draft': track.get('draft', False)})
        playlists = manifest.get('playlists', [])
        require(isinstance(playlists, list) and len(playlists) <= 20 and all(isinstance(p, str) and re.fullmatch(r'[A-Za-z0-9_-]{1,100}', p) for p in playlists) and len(set(playlists)) == len(playlists), 'Invalid playlist IDs.')
        plan = {'channel_id': channel_id, 'channel_title': identity['title'], 'publication_id': manifest['publication_id'],
                'metadata': body, 'final_status': status, 'notify_subscribers': manifest.get('notify_subscribers', False),
                'video': video, 'thumbnail': thumbnail, 'captions': tracks, 'playlists': playlists}
        review = self.review(plan)
        plan['confirmation_hash'] = hashlib.sha256(json.dumps(review, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        plan_id = hashlib.sha256((channel_id + '\n' + manifest['publication_id']).encode()).hexdigest()
        plan_path, state_path = self.paths(plan_id)
        with self.locked(plan_id):
            if state_path.exists():
                previous = self.read(plan_path)
                state = self.read(state_path)
                require(state['phase'] == 'prepared' or previous['confirmation_hash'] == plan['confirmation_hash'], 'This publication has already started with different content. Inspect its status; a new preview cannot silently replace it.')
            else:
                state = {'phase': 'prepared'}
            self.write(plan_path, plan)
            self.write(state_path, state)
        return {'plan_id': plan_id, 'confirmation_hash': plan['confirmation_hash'], 'review': review, 'phase': state['phase'],
                'next': 'Review the exact channel, files, disclosures, metadata and schedule with the user before publish_publication. Preparing this plan uploads no media.'}

    def review(self, plan):
        def public_file(value):
            return {key: value[key] for key in ('name', 'size', 'sha256', 'mime')} if value else None
        return {'channel_id': plan['channel_id'], 'channel_title': plan['channel_title'], 'publication_id': plan['publication_id'],
                'metadata': plan['metadata'], 'final_status': plan['final_status'], 'notify_subscribers': plan['notify_subscribers'],
                'video': public_file(plan['video']), 'thumbnail': public_file(plan['thumbnail']),
                'captions': [dict(t, file=public_file(t['file'])) for t in plan['captions']], 'playlists': plan['playlists']}

    def status(self, channel_id, plan_id):
        plan_path, state_path = self.paths(plan_id)
        plan, state = self.read(plan_path), self.read(state_path)
        require(plan['channel_id'] == channel_id, 'Publication belongs to a different channel.')
        return {'plan_id': plan_id, 'channel_id': channel_id, 'channel_title': plan['channel_title'],
                'phase': state['phase'], 'video_id': state.get('video_id'),
                'video_url': 'https://www.youtube.com/watch?v=' + state['video_id'] if state.get('video_id') else None,
                'uploaded_bytes': state.get('offset', 0), 'total_bytes': plan['video']['size'],
                'caption_ids': state.get('caption_ids', []), 'playlist_ids': state.get('playlist_ids', []),
                'intended_status': plan['final_status'], 'receipt': state.get('receipt')}

    def update_paths(self, plan_id):
        self.paths(plan_id)
        return self.private / ('updateplan-' + plan_id + '.json'), self.private / ('updatestate-' + plan_id + '.json')

    def reply_paths(self, plan_id):
        self.paths(plan_id)
        return self.private / ('replyplan-' + plan_id + '.json'), self.private / ('replystate-' + plan_id + '.json')

    def reply_target(self, channel_id, video_id, thread_id):
        require(isinstance(channel_id, str) and CHANNEL_ID.fullmatch(channel_id) and
                isinstance(video_id, str) and VIDEO_ID.fullmatch(video_id) and
                isinstance(thread_id, str) and COMMENT_ID.fullmatch(thread_id), 'Invalid reply target.')
        return content_hash(['comment-reply-lock', channel_id, video_id, thread_id])

    def reply_result(self, plan_id, plan, state):
        phase = state['phase']
        if phase == 'complete':
            return {'plan_id': plan_id, 'phase': phase, 'receipt': state['receipt']}
        if phase == 'attempted':
            return {'plan_id': plan_id, 'phase': 'verifying' if state.get('reply_id') else 'uncertain',
                    'next': 'This reply was attempted and will never be resent. Retry only this same plan for readback when its reply ID is known. Otherwise inspect the selected thread in YouTube Studio; do not create another draft to bypass uncertainty.'}
        require(phase == 'prepared', 'Invalid reply state; inspect before continuing.')
        return {'plan_id': plan_id, 'confirmation_hash': plan['confirmation_hash'], 'phase': phase,
                'review': plan['review'],
                'next': 'Show the exact channel, video, original comment and reply to the user. Publish only after approval covers this text, target and Google destination. The hash binds content, not consent.'}

    def prepare_reply(self, channel_id, video_id, thread_id, reply_text):
        lock = self.reply_target(channel_id, video_id, thread_id)
        validate_request('comment_reply', 'PREVIEW', {'channel_id': channel_id, 'video_id': video_id,
            'thread_id': thread_id, 'parent_comment_id': thread_id, 'reply_text': reply_text, 'context_hash': '0' * 64})
        plan_id = content_hash(['comment-reply', channel_id, video_id, thread_id, reply_text])
        plan_path, state_path = self.reply_paths(plan_id)
        guard_path = self.private / ('replyguard-' + lock + '.json')
        with self.locked(lock):
            if guard_path.exists():
                guarded = self.read(guard_path)['plan_id']
                guarded_state = self.read(self.reply_paths(guarded)[1])
                require(guarded == plan_id or guarded_state['phase'] == 'complete',
                        'A previous reply on this thread is unconfirmed. Inspect it and recover only that same plan before preparing a different reply.')
            if state_path.exists():
                previous, state = self.read(plan_path), self.read(state_path)
                if state['phase'] != 'prepared':
                    return self.reply_result(plan_id, previous, state)
            context = self.youtube.comment_thread(channel_id, video_id, thread_id)
            snapshot = reply_snapshot(channel_id, video_id, thread_id, context['identity'], context['video'], context['thread'])
            review = {'format': 'comment-reply-v1', 'target': snapshot, 'reply_text': reply_text,
                      'destination': 'https://www.googleapis.com/youtube/v3/comments',
                      'verification_limits': ['YouTube may moderate or hide an accepted reply; API acceptance/readback is not proof of public visibility.',
                          'The API has no documented idempotency key or atomic parent-snapshot precondition. A parent may change between the final read and the POST.',
                          'An unconfirmed attempt is never resent and blocks new reply drafts on this thread pending inspection.']}
            plan = {'review': review, 'confirmation_hash': content_hash(review)}
            self.write(plan_path, plan)
            self.write(state_path, {'phase': 'prepared'})
            return self.reply_result(plan_id, plan, {'phase': 'prepared'})

    def publish_reply(self, channel_id, plan_id, confirmation_hash):
        plan_path, state_path = self.reply_paths(plan_id)
        plan = self.read(plan_path)
        review = plan['review']
        target = review['target']
        lock = self.reply_target(channel_id, target['video_id'], target['thread_id'])
        guard_path = self.private / ('replyguard-' + lock + '.json')
        with self.locked(lock):
            plan, state = self.read(plan_path), self.read(state_path)
            require(plan['review'] == review and target['channel_id'] == channel_id and
                    plan['confirmation_hash'] == confirmation_hash == content_hash(review),
                    'The channel or exact reviewed reply confirmation does not match.')
            if state['phase'] == 'complete' or state['phase'] == 'attempted' and not state.get('reply_id'):
                return self.reply_result(plan_id, plan, state)
            require(state['phase'] in ('prepared', 'attempted'), 'Invalid reply state; inspect before continuing.')
            if state['phase'] == 'prepared':
                if guard_path.exists():
                    guarded = self.read(guard_path)['plan_id']
                    require(guarded == plan_id or self.read(self.reply_paths(guarded)[1])['phase'] == 'complete',
                            'Another unconfirmed reply blocks this thread. No new reply was sent.')
                context = self.youtube.comment_thread(channel_id, target['video_id'], target['thread_id'])
                current = reply_snapshot(channel_id, target['video_id'], target['thread_id'], context['identity'], context['video'], context['thread'])
                require(current == target, 'The original comment or target changed after preview. Prepare and approve a fresh preview; nothing was posted.')
                token = self.youtube.access_token(channel_id)
                args = {'channel_id': channel_id, 'video_id': target['video_id'], 'thread_id': target['thread_id'],
                        'parent_comment_id': target['parent_comment']['comment_id'], 'reply_text': review['reply_text'],
                        'context_hash': content_hash(target)}
                validate_request('comment_reply', token, args)
                self.youtube.google.confirm_write('comment_reply', token, args, channel_id, plan_id, confirmation_hash)
                self.write(guard_path, {'plan_id': plan_id})
                state = {'phase': 'attempted'}
                self.write(state_path, state)
                try:
                    response = self.youtube.google.publication('comment_reply', token, args)
                except Exception:
                    return self.reply_result(plan_id, plan, state)
                identifier = response.get('id') if isinstance(response, dict) else None
                if not isinstance(identifier, str) or not COMMENT_ID.fullmatch(identifier):
                    return self.reply_result(plan_id, plan, state)
                state['reply_id'] = identifier
                self.write(state_path, state)
            else:
                self.youtube.comment_access(channel_id, target['video_id'])
                token = self.youtube.access_token(channel_id)
            try:
                response = self.youtube.google.publication('comment_reply_status', token, {'reply_id': state['reply_id']})
            except Exception:
                return self.reply_result(plan_id, plan, state)
            rows = response.get('items', []) if isinstance(response, dict) else []
            if len(rows) != 1 or not isinstance(rows[0], dict):
                return self.reply_result(plan_id, plan, state)
            item, snippet = rows[0], rows[0].get('snippet', {})
            if not isinstance(snippet, dict):
                return self.reply_result(plan_id, plan, state)
            author = snippet.get('authorChannelId', {})
            if item.get('id') != state['reply_id'] or snippet.get('parentId') != target['parent_comment']['comment_id'] or not isinstance(author, dict) or author.get('value') != channel_id or snippet.get('textOriginal', snippet.get('textDisplay')) != review['reply_text']:
                return self.reply_result(plan_id, plan, state)
            receipt = {'channel_id': channel_id, 'channel_title': target['channel_title'], 'video_id': target['video_id'],
                       'thread_id': target['thread_id'], 'parent_comment_id': target['parent_comment']['comment_id'],
                       'reply_id': state['reply_id'], 'reply_text': review['reply_text'], 'api_accepted': True,
                       'reply_url': 'https://www.youtube.com/watch?v=' + target['video_id'] + '&lc=' + state['reply_id'],
                       'moderation_status': snippet.get('moderationStatus', 'not_reported'), 'public_visibility_verified': False,
                       'verified_on': datetime.now(timezone.utc).isoformat()}
            self.write(state_path, {'phase': 'complete', 'receipt': receipt})
            return {'plan_id': plan_id, 'phase': 'complete', 'receipt': receipt}

    def update_video(self, channel_id, video_id, token):
        require(isinstance(video_id, str) and VIDEO_ID.fullmatch(video_id), 'Invalid video ID.')
        rows = self.youtube.google.publication('video_status', token, {'video_id': video_id}).get('items', [])
        require(len(rows) == 1 and rows[0].get('id') == video_id and rows[0].get('snippet', {}).get('channelId') == channel_id,
                'The video is unavailable or does not belong to the selected channel.')
        return rows[0]

    def video_captions(self, channel_id, video_id):
        token = self.youtube.access_token(channel_id)
        self.update_video(channel_id, video_id, token)
        rows = self.youtube.google.publication('caption_status', token, {'video_id': video_id}).get('items', [])
        require(all(row.get('snippet', {}).get('videoId') == video_id for row in rows), 'Caption ownership could not be verified.')
        return {'channel_id': channel_id, 'video_id': video_id, 'captions': rows}

    def asset_paths(self, plan_id):
        self.paths(plan_id)
        return self.private / ('assetplan-' + plan_id + '.json'), self.private / ('assetstate-' + plan_id + '.json')

    def caption_track(self, token, video_id, caption_id):
        rows = self.youtube.google.publication('caption_status', token, {'video_id': video_id}).get('items', [])
        matches = [row for row in rows if row.get('id') == caption_id and row.get('snippet', {}).get('videoId') == video_id]
        require(len(matches) == 1, 'The exact caption track does not belong to the selected video.')
        require(matches[0]['snippet'].get('trackKind') == 'standard', 'Only existing standard caption tracks can be replaced.')
        return matches[0]

    def branding_channel(self, channel_id, token):
        require(isinstance(channel_id, str) and CHANNEL_ID.fullmatch(channel_id), 'Invalid channel ID.')
        rows = self.youtube.google.publication('channel_branding', token, {'channel_id': channel_id}).get('items', [])
        require(len(rows) == 1 and rows[0].get('id') == channel_id,
                'The access token does not belong to the selected channel.')
        return rows[0]

    def channel_branding(self, channel_id):
        channel = self.branding_channel(channel_id, self.youtube.access_token(channel_id))
        return {'channel_id': channel_id, 'etag': channel.get('etag'), **branding_snapshot(channel)}

    def branding_paths(self, plan_id):
        self.paths(plan_id)
        return self.private / ('brandingplan-' + plan_id + '.json'), self.private / ('brandingstate-' + plan_id + '.json')

    def prepare_channel_update(self, channel_id, description=None, banner_file=None):
        require((description is not None) != (banner_file is not None),
                'Prepare exactly one channel description or banner update at a time.')
        if description is not None:
            text(description, 1000, 'channel description')
        staged = asset(self.uploads, banner_file, kind='banner') if banner_file is not None else None
        channel = self.branding_channel(channel_id, self.youtube.access_token(channel_id))
        before = branding_snapshot(channel)
        after = deepcopy(before)
        operation = 'description' if description is not None else 'banner'
        limits = []
        if description is not None:
            after['channel']['description'] = description
            language = before['channel'].get('defaultLanguage')
            alias = {'title': before['title'], 'description': before['channel'].get('description', '')}
            if language and before['localizations'].get(language) == alias:
                after['localizations'][language] = {**alias, 'description': description}
            changed = [] if same_branding(before, after) else ['description']
        else:
            after['banner_url'] = None
            changed = ['banner']
            limits = ['Banner uploads have no documented conditional-write precondition. A snapshot check cannot prevent a concurrent change during upload.',
                      'Verification checks the upload acknowledgment, Google image identity URL and preserved metadata, not CDN pixels or propagation.',
                      'An uncertain banner attempt is never resent. Inspect YouTube Studio before any new replacement plan.']
        review = {'format': 'channel-branding-v1', 'channel_id': channel_id, 'channel_title': before['title'],
                  'channel_url': 'https://www.youtube.com/channel/' + channel_id,
                  'operation': operation, 'etag': channel.get('etag'), 'before': before, 'after': after,
                  'changed_fields': changed, 'banner': staged, 'verification_limits': limits}
        validate_request('channel_description' if operation == 'description' else 'channel_banner', 'PREVIEW',
                         {'channel_id': channel_id, 'branding': after['channel'], 'etag': review['etag']} if operation == 'description' else
                         {'channel_id': channel_id, 'file': staged})
        confirmation = hashlib.sha256(json.dumps(review, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        plan_id = hashlib.sha256(('channel-branding\n' + confirmation).encode()).hexdigest()
        plan_path, state_path = self.branding_paths(plan_id)
        with self.locked(hashlib.sha256(('channel-branding-lock\n' + channel_id).encode()).hexdigest()):
            if not state_path.exists():
                self.write(plan_path, {'review': review, 'confirmation_hash': confirmation})
                self.write(state_path, {'phase': 'prepared'})
        return {'plan_id': plan_id, 'confirmation_hash': confirmation, 'review': review,
                'phase': self.read(state_path)['phase'],
                'next': 'Review the exact channel, before/after values, banner hash and limits. Apply only after explicit approval for this transfer to Google. A confirmation hash is not consent.'}

    def apply_channel_update(self, channel_id, plan_id, confirmation_hash):
        require(isinstance(channel_id, str) and CHANNEL_ID.fullmatch(channel_id), 'Invalid channel ID.')
        plan_path, state_path = self.branding_paths(plan_id)
        lock = hashlib.sha256(('channel-branding-lock\n' + channel_id).encode()).hexdigest()
        with self.locked(lock):
            plan, state = self.read(plan_path), self.read(state_path)
            review = plan['review']
            digest = hashlib.sha256(json.dumps(review, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
            require(review['channel_id'] == channel_id and digest == plan['confirmation_hash'] == confirmation_hash,
                    'The channel or exact reviewed branding confirmation does not match.')
            if state['phase'] == 'complete':
                return {'plan_id': plan_id, 'phase': 'complete', 'receipt': state['receipt']}
            require(state['phase'] in ('prepared', 'attempted'), 'Invalid branding state; inspect before continuing.')
            require(PUBLISH_SCOPE in self.read(self.private / (channel_id + '.json')).get('scopes', []),
                    'Channel updates require existing Publish & Manage consent.')
            token = self.youtube.access_token(channel_id)
            channel = self.branding_channel(channel_id, token)
            current = branding_snapshot(channel)
            banner = review['operation'] == 'banner'
            if state['phase'] == 'prepared' and review['changed_fields']:
                require(same_branding(current, review['before']) and channel.get('etag') == review['etag'],
                        'Channel branding changed after preview. Prepare and approve a fresh plan; nothing was overwritten.')
                if banner:
                    asset(self.uploads, review['banner']['name'], kind='banner', expected=review['banner'])
                    arguments = {'channel_id': channel_id, 'file': review['banner']}
                else:
                    arguments = {'channel_id': channel_id, 'branding': review['after']['channel'], 'etag': review['etag']}
                operation = 'channel_banner' if banner else 'channel_description'
                validate_request(operation, token, arguments)
                self.youtube.google.confirm_write(operation, token, arguments, channel_id, plan_id, confirmation_hash)
                self.write(state_path, {'phase': 'attempted'})
                state = {'phase': 'attempted'}
                response = self.youtube.google.publication(operation, token, arguments)
                if banner:
                    banner_key(response.get('url'))
                    state['accepted_banner_url'] = response['url']
                    self.write(state_path, state)
                channel = self.branding_channel(channel_id, token)
                current = branding_snapshot(channel)
            if banner and not state.get('accepted_banner_url'):
                return {'plan_id': plan_id, 'phase': 'uncertain',
                        'next': 'Banner acknowledgment is unavailable. Inspect YouTube Studio; this plan will never resend the upload.'}
            for unused in range(4):
                preserved = same_branding(current, review['after'], without_banner=banner)
                matched_banner = not banner or (current['banner_url'] and banner_key(current['banner_url']) == banner_key(state['accepted_banner_url']))
                if preserved and matched_banner:
                    break
                time.sleep(.5)
                current = branding_snapshot(self.branding_channel(channel_id, token))
            else:
                return {'plan_id': plan_id, 'phase': 'verifying',
                        'next': 'Branding readback does not yet match. Retry only this same plan for reads; no write is resent. Inspect Studio before creating a replacement plan.'}
            receipt = {'channel_id': channel_id, 'channel_title': current['title'], 'operation': review['operation'],
                       'changed_fields': review['changed_fields'], 'verified_branding': current,
                       'verified_on': datetime.now(timezone.utc).isoformat(), 'verification_limits': review['verification_limits']}
            if banner:
                receipt.update(banner_sha256=review['banner']['sha256'], api_accepted=True,
                               accepted_banner_url=state['accepted_banner_url'], pixels_verified=False)
            self.write(state_path, {'phase': 'complete', 'receipt': receipt})
            return {'plan_id': plan_id, 'phase': 'complete', 'receipt': receipt}

    def prepare_asset_update(self, channel_id, video_id, thumbnail_file=None, caption_id=None, caption_file=None):
        require((thumbnail_file is not None and caption_id is None and caption_file is None) or
                (thumbnail_file is None and caption_id is not None and caption_file is not None),
                'Prepare exactly one thumbnail replacement or one existing caption track replacement.')
        kind = 'thumbnail' if thumbnail_file is not None else 'caption'
        value = asset(self.uploads, thumbnail_file if kind == 'thumbnail' else caption_file, kind=kind)
        identity = self.youtube.channel(channel_id)
        token = self.youtube.access_token(channel_id)
        video = self.update_video(channel_id, video_id, token)
        review = {'channel_id': channel_id, 'channel_title': identity['title'], 'video_id': video_id,
                  'video_url': 'https://www.youtube.com/watch?v=' + video_id, 'kind': kind,
                  'file': {key: value[key] for key in ('name', 'size', 'sha256', 'mime')},
                  'preserved_video': update_snapshot(video)}
        if kind == 'caption':
            require(isinstance(caption_id, str) and CAPTION_ID.fullmatch(caption_id), 'Invalid caption track ID.')
            track = self.caption_track(token, video_id, caption_id)
            require(track['snippet'].get('status') == 'serving', 'Wait until the existing caption track is serving before preparing its replacement.')
            content = read_asset_bytes(self.uploads, value).decode('utf-8-sig')
            before = self.youtube.google.publication('caption_download', token, {'caption_id': caption_id})['caption_text']
            review.update(caption_id=caption_id, preserved_caption=caption_snapshot(track),
                          before_cues_sha256=caption_digest(before), after_cues_sha256=caption_digest(content),
                          verification='Downloaded cue text and millisecond timings; presentation styling is not compared.')
            source = {'caption_etag': track.get('etag')}
        else:
            review['verification'] = 'YouTube API acceptance only; image pixels and CDN propagation cannot be verified by this API.'
            source = {'thumbnails': video.get('snippet', {}).get('thumbnails', {})}
        confirmation = hashlib.sha256(json.dumps(review, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        plan_id = hashlib.sha256(('video-assets\n' + confirmation).encode()).hexdigest()
        plan_path, state_path = self.asset_paths(plan_id)
        if state_path.exists() and self.read(state_path)['phase'] in ('complete', 'blocked'):
            plan_id = hashlib.sha256((plan_id + os.urandom(16).hex()).encode()).hexdigest()
            plan_path, state_path = self.asset_paths(plan_id)
        with self.locked(plan_id):
            if not state_path.exists() or self.read(state_path)['phase'] == 'prepared':
                self.write(plan_path, {'review': review, 'file': value, 'source': source, 'confirmation_hash': confirmation})
                self.write(state_path, {'phase': 'prepared'})
        return {'plan_id': plan_id, 'confirmation_hash': confirmation, 'review': review,
                'phase': self.read(state_path)['phase'],
                'next': 'Obtain approval for this exact file, target and Google destination before apply_video_asset_update.'}

    def apply_asset_update(self, channel_id, plan_id, confirmation_hash):
        plan_path, state_path = self.asset_paths(plan_id)
        with self.locked(plan_id):
            plan, state = self.read(plan_path), self.read(state_path)
            review = plan['review']
            require(review['channel_id'] == channel_id and content_hash(review) == plan['confirmation_hash'] == confirmation_hash,
                    'The channel or reviewed asset confirmation does not match.')
            if state['phase'] == 'complete':
                return {'plan_id': plan_id, 'phase': 'complete', 'receipt': state['receipt']}
            if state['phase'] == 'blocked':
                return {'plan_id': plan_id, **video_write_block(state['reason_code'], review['video_id'])}
            require(state['phase'] in ('prepared', 'attempted', 'accepted'), 'Invalid asset update state.')
            record = self.read(self.private / (channel_id + '.json'))
            require(PUBLISH_SCOPE in record.get('scopes', []), 'Asset updates require Publish & Manage consent.')
            token = self.youtube.access_token(channel_id)
            mine = self.youtube.google.request('GET', 'www.googleapis.com', '/youtube/v3/channels',
                query={'part': 'id,snippet', 'mine': 'true'}, token=token).get('items', [])
            require(len(mine) == 1 and mine[0]['id'] == channel_id, 'The access token does not belong to the selected channel.')
            video = self.update_video(channel_id, review['video_id'], token)
            require(same_update_snapshot(update_snapshot(video), review['preserved_video']),
                    'Video metadata or settings changed after preview. No further asset write was attempted.')
            kind = review['kind']
            if state['phase'] == 'prepared':
                asset(self.uploads, plan['file']['name'], kind=kind, expected=plan['file'])
                if kind == 'thumbnail':
                    require(video.get('processingDetails', {}).get('processingStatus') == 'succeeded', 'Wait for video processing before changing its thumbnail.')
                    require(video.get('snippet', {}).get('thumbnails', {}) == plan['source']['thumbnails'], 'Thumbnail metadata changed after preview.')
                    operation, arguments = 'thumbnail', {'video_id': review['video_id'], 'file': plan['file']}
                else:
                    track = self.caption_track(token, review['video_id'], review['caption_id'])
                    require(track.get('etag') == plan['source']['caption_etag'] and caption_snapshot(track) == review['preserved_caption'],
                            'The caption track changed after preview. Prepare and approve a fresh replacement.')
                    actual = self.youtube.google.publication('caption_download', token, {'caption_id': review['caption_id']})['caption_text']
                    require(caption_digest(actual) == review['before_cues_sha256'], 'Caption contents changed after preview.')
                    operation, arguments = 'caption_update', {'caption_id': review['caption_id'], 'file': plan['file'], 'etag': track.get('etag')}
                validate_request(operation, token, arguments)
                self.youtube.google.confirm_write(operation, token, arguments, channel_id, plan_id, confirmation_hash)
                state['phase'] = 'attempted'
                self.write(state_path, state)
                try:
                    result = self.youtube.google.publication(operation, token, arguments)
                except VideoWriteBlocked as exc:
                    self.write(state_path, {'phase': 'blocked', 'reason_code': exc.code})
                    return {'plan_id': plan_id, **exc.result}
                if kind == 'thumbnail':
                    require(isinstance(result.get('items'), list) and bool(result['items']), 'YouTube did not acknowledge the thumbnail. Inspect before retrying; it will not be resent.')
                else:
                    require(result.get('id') == review['caption_id'], 'YouTube returned a different caption track. Inspect before continuing.')
                state['phase'] = 'accepted'
                self.write(state_path, state)
            if kind == 'thumbnail' and state['phase'] == 'attempted':
                return {'plan_id': plan_id, 'phase': 'uncertain', 'next': 'The thumbnail write result is unknown. Inspect in YouTube Studio. This plan will never resend it.'}
            if kind == 'caption':
                track = self.caption_track(token, review['video_id'], review['caption_id'])
                require(caption_snapshot(track) == review['preserved_caption'], 'Caption track settings differ from the approved plan.')
                status = track.get('snippet', {}).get('status')
                require(status != 'failed', 'YouTube caption processing failed. This plan will not resend the file.')
                if status != 'serving':
                    return {'plan_id': plan_id, 'phase': 'verifying', 'next': 'Retry this same plan for read-only caption verification.'}
                actual = self.youtube.google.publication('caption_download', token, {'caption_id': review['caption_id']})['caption_text']
                if caption_digest(actual) != review['after_cues_sha256']:
                    require(caption_digest(actual) == review['before_cues_sha256'], 'Caption readback differs from both approved versions. Inspect before continuing.')
                    return {'plan_id': plan_id, 'phase': 'verifying', 'next': 'Caption readback is pending. Retry this same plan; it will not repeat a write.'}
            video = self.update_video(channel_id, review['video_id'], token)
            require(same_update_snapshot(update_snapshot(video), review['preserved_video']), 'Video metadata or visibility changed during asset verification.')
            receipt = {'channel_id': channel_id, 'video_id': review['video_id'], 'kind': kind,
                       'uploaded_sha256': review['file']['sha256'], 'verified_status': video['status']['privacyStatus'],
                       'verification': review['verification'], 'verified_on': datetime.now(timezone.utc).isoformat()}
            if kind == 'caption':
                receipt.update(caption_id=review['caption_id'], cues_sha256=review['after_cues_sha256'])
            self.write(state_path, {'phase': 'complete', 'receipt': receipt})
            return {'plan_id': plan_id, 'phase': 'complete', 'receipt': receipt}

    def prepare_update(self, channel_id, video_id, title=None, description=None, **fields):
        require(not set(fields) - (set(EDIT_FIELDS) - {'title', 'description'}), 'Unsupported existing-video edit field.')
        require(title is not None or description is not None or bool(fields), 'Specify at least one existing-video field to update.')
        if title is not None:
            text(title, 100, 'title', required=True)
            require(not any(c in title for c in '<>'), 'Titles cannot contain angle brackets.')
        if description is not None:
            text(description, 5000, 'description', byte_limit=True)
        identity = self.youtube.channel(channel_id)
        video = self.update_video(channel_id, video_id, self.youtube.access_token(channel_id))
        before = metadata_snapshot(video)
        after = deepcopy(before)
        fields = {**({'title': title} if title is not None else {}), **({'description': description} if description is not None else {}), **fields}
        for field, value in fields.items():
            part, key = EDIT_FIELDS[field]
            if field == 'publish_at':
                require(isinstance(value, str), 'Use an ISO 8601 schedule or an empty string to cancel it.')
                if not value:
                    after['status'].pop('publishAt', None)
                    continue
                require(before['status'].get('privacyStatus') == 'private', 'Only an eligible private, never-published video can be scheduled. YouTube enforces publication history.')
                value = timestamp(value, future=True)
            elif field == 'recording_date':
                value = timestamp(value)
            elif field == 'tags':
                require(isinstance(value, list) and all(isinstance(tag, str) and 1 <= len(tag) <= 100 for tag in value), 'Tags must be strings of at most 100 characters.')
                require(all(len(tag) != 1 or ord(tag) > 255 for tag in value), 'YouTube drops single-character ASCII/Latin-1 tags; use longer tags.')
                require(len({tag.casefold() for tag in value}) == len(value), 'Duplicate tags are not supported.')
            if key is None:
                after[part] = deepcopy(value)
            else:
                after[part][key] = deepcopy(value)
        old_language = before['snippet'].get('defaultLanguage')
        old_alias = {key: before['snippet'][key] for key in ('title', 'description')}
        new_alias = {key: after['snippet'][key] for key in ('title', 'description')}
        if 'localizations' not in fields and old_language == after['snippet'].get('defaultLanguage') and before['localizations'].get(old_language) == old_alias:
            after['localizations'][old_language] = new_alias
        if 'localizations' in fields and isinstance(after['localizations'], dict):
            language = after['snippet'].get('defaultLanguage')
            require(language not in after['localizations'] or after['localizations'][language] == new_alias,
                    'Edit default-language text with title/description; its localization entry must match those main values.')
        validate_metadata({**after, 'status': {'privacyStatus': 'private'}})
        if any(EDIT_FIELDS[field][0] == 'status' for field in fields):
            validate_status(after['status'])
        parts = sorted(part for part in {EDIT_FIELDS[field][0] for field in fields} if after[part] != before[part])
        if parts:
            validate_edit_parts({part: after[part] for part in parts})
        changed = [field for field, (part, key) in EDIT_FIELDS.items()
                   if field in fields and (before[part] if key is None else before[part].get(key)) != (after[part] if key is None else after[part].get(key))]
        review = {'channel_id': channel_id, 'channel_title': identity['title'], 'video_id': video_id,
                  'video_url': 'https://www.youtube.com/watch?v=' + video_id, 'before': before, 'after': after,
                  'changed_fields': changed, 'format': 'metadata-v2', 'parts': parts,
                  'verification_limits': ['synthetic_media: prior value is not readable; verification requires its write-response acknowledgment.'] if 'synthetic_media' in fields else []}
        confirmation = hashlib.sha256(json.dumps(review, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        plan_id = hashlib.sha256(('video-update\n' + confirmation).encode()).hexdigest()
        plan_path, state_path = self.update_paths(plan_id)
        with self.locked(plan_id):
            if state_path.exists() and self.read(state_path)['phase'] in ('complete', 'blocked'):
                plan_id = hashlib.sha256((plan_id + os.urandom(16).hex()).encode()).hexdigest()
                plan_path, state_path = self.update_paths(plan_id)
            if not state_path.exists():
                self.write(plan_path, {'review': review, 'confirmation_hash': confirmation})
                self.write(state_path, {'phase': 'prepared'})
        return {'plan_id': plan_id, 'confirmation_hash': confirmation, 'review': review,
                'phase': self.read(state_path)['phase'],
                'next': 'Review the complete before/after metadata, visibility, schedule and verification limits before approval for apply_video_update. Preparing writes no video metadata.'}

    def apply_update(self, channel_id, plan_id, confirmation_hash):
        plan_path, state_path = self.update_paths(plan_id)
        with self.locked(plan_id):
            plan, state = self.read(plan_path), self.read(state_path)
            review = plan['review']
            require(review['channel_id'] == channel_id and content_hash(review) == plan['confirmation_hash'] == confirmation_hash,
                    'The channel or reviewed update confirmation does not match.')
            if state['phase'] == 'complete':
                return {'plan_id': plan_id, 'phase': 'complete', 'receipt': state['receipt']}
            if state['phase'] == 'blocked':
                return {'plan_id': plan_id, **video_write_block(state['reason_code'], review['video_id'])}
            require(state['phase'] in ('prepared', 'attempted'), 'Invalid update state; inspect before continuing.')
            record = self.read(self.private / (channel_id + '.json'))
            require(PUBLISH_SCOPE in record.get('scopes', []), 'Updating videos requires Publish & Manage consent.')
            token = self.youtube.access_token(channel_id)
            mine = self.youtube.google.request('GET', 'www.googleapis.com', '/youtube/v3/channels',
                query={'part': 'id,snippet', 'mine': 'true'}, token=token).get('items', [])
            require(len(mine) == 1 and mine[0]['id'] == channel_id, 'The access token does not belong to the selected channel.')
            video = self.update_video(channel_id, review['video_id'], token)
            extended = review.get('format') == 'metadata-v2'
            snapshot = metadata_snapshot if extended else update_snapshot
            matches = same_metadata_snapshot if extended else same_update_snapshot
            current = snapshot(video)
            disclosure = extended and 'synthetic_media' in review['changed_fields']
            if state['phase'] == 'prepared' and (not matches(current, review['after']) or disclosure):
                require(matches(current, review['before']),
                        'Video metadata or settings changed after preview. Prepare and approve a new update; nothing was overwritten.')
                etag = video.get('etag')
                parts = review['parts'] if extended else ['snippet']
                operation = 'update_snippet' if parts == ['snippet'] else 'update_metadata'
                arguments = {'video_id': review['video_id'], 'etag': etag}
                arguments.update({'snippet': review['after']['snippet']} if operation == 'update_snippet' else
                                 {'metadata': {part: review['after'][part] for part in parts}})
                validate_request(operation, token, arguments)
                self.youtube.google.confirm_write(operation, token, arguments, channel_id, plan_id, confirmation_hash)
                state['phase'] = 'attempted'
                self.write(state_path, state)
                try:
                    response = self.youtube.google.publication(operation, token, arguments)
                except VideoWriteBlocked as exc:
                    self.write(state_path, {'phase': 'blocked', 'reason_code': exc.code})
                    return {'plan_id': plan_id, **exc.result}
                if disclosure and response.get('id') == review['video_id'] and response.get('status', {}).get('containsSyntheticMedia') is review['after']['status']['containsSyntheticMedia']:
                    state['acknowledged_synthetic_media'] = response['status']['containsSyntheticMedia']
                    self.write(state_path, state)
                current = snapshot(self.update_video(channel_id, review['video_id'], token))
            if disclosure and 'acknowledged_synthetic_media' not in state:
                return {'plan_id': plan_id, 'phase': 'uncertain', 'next': 'Synthetic-media disclosure is not readable through videos.list and its write acknowledgment is unavailable. Inspect in YouTube Studio; this plan will never resend it.'}
            if state['phase'] == 'attempted':
                for _ in range(4):
                    if matches(current, review['after'], allow_audio_default=True):
                        break
                    time.sleep(0.5)
                    current = snapshot(self.update_video(channel_id, review['video_id'], token))
                if matches(current, review['before'], allow_audio_default=True) and not matches(current, review['after'], allow_audio_default=True):
                    return {'plan_id': plan_id, 'phase': 'verifying',
                            'next': 'YouTube readback is pending. Retry this same plan to read again; no additional write will be attempted.'}
            require(matches(current, review['after'], allow_audio_default=state['phase'] == 'attempted'), 'Video update readback differs from the approved plan. Inspect before retrying.')
            receipt = {'channel_id': channel_id, 'video_id': review['video_id'], 'video_url': review['video_url'],
                       'title': current['snippet']['title'], 'description': current['snippet']['description'],
                       'verified_status': current['status'].get('privacyStatus'),
                       'verified_on': datetime.now(timezone.utc).isoformat(),
                       'server_added_fields': {key: current['snippet'][key] for key in ('defaultAudioLanguage',)
                                               if key not in review['after']['snippet'] and key in current['snippet']}}
            if extended:
                receipt.update(verified_metadata=current, changed_fields=review['changed_fields'],
                               acknowledged_write_only_fields={'containsSyntheticMedia': state['acknowledged_synthetic_media']} if disclosure else {})
                language = current['snippet'].get('defaultLanguage')
                alias = {key: current['snippet'][key] for key in ('title', 'description')}
                receipt['server_added_localizations'] = {language: alias} if language and language not in review['after']['localizations'] and current['localizations'].get(language) == alias else {}
            self.write(state_path, {'phase': 'complete', 'receipt': receipt})
            return {'plan_id': plan_id, 'phase': 'complete', 'receipt': receipt}

    def advance(self, channel_id, plan_id, confirmation_hash):
        plan_path, state_path = self.paths(plan_id)
        with self.locked(plan_id):
            plan, state = self.read(plan_path), self.read(state_path)
            require(plan['channel_id'] == channel_id and confirmation_hash == plan['confirmation_hash'] == content_hash(self.review(plan)), 'The channel or reviewed publication confirmation does not match.')
            if state['phase'] == 'complete':
                return self.status(channel_id, plan_id)
            for value, kind in [(plan['video'], 'video'), (plan['thumbnail'], 'thumbnail'), *[(t['file'], 'caption') for t in plan['captions']]]:
                if value:
                    asset(self.uploads, value['name'], kind=kind, expected=value, full_hash=False)
            token = self.youtube.access_token(channel_id)
            record = self.read(self.private / (channel_id + '.json'))
            require(PUBLISH_SCOPE in record.get('scopes', []), 'This channel has read-only consent. Authorize it once with --publishing before media transfer.')
            mine = self.youtube.google.request('GET', 'www.googleapis.com', '/youtube/v3/channels', query={'part': 'id,snippet', 'mine': 'true'}, token=token).get('items', [])
            require(len(mine) == 1 and mine[0]['id'] == channel_id, 'The access token does not belong to the explicitly selected channel.')

            def remote(operation, **arguments):
                return self.youtube.google.publication(operation, token, arguments)

            def write_step(operation, journal=None, **arguments):
                self.youtube.google.confirm_write(operation, token, arguments, channel_id, plan_id, confirmation_hash)
                if journal:
                    state.update(journal)
                    save()
                return remote(operation, **arguments)

            def save():
                self.write(state_path, state)

            video = None
            if state.get('video_id'):
                response = remote('video_status', video_id=state['video_id'])
                items = response.get('items', [])
                require(len(items) == 1 and items[0].get('snippet', {}).get('channelId') == channel_id, 'The uploaded video could not be verified on the selected channel.')
                video = items[0]
                require(video.get('status', {}).get('privacyStatus') == 'private' or state['phase'] == 'finalize' and state.get('finalize_attempted'), 'Video visibility changed outside this job. Review it before continuing; no publication write was attempted.')
            phase = state['phase']
            if phase == 'prepared':
                asset(self.uploads, plan['video']['name'], kind='video', expected=plan['video'])
                result = write_step('upload_start', metadata=plan['metadata'], file=plan['video'], notify_subscribers=plan['notify_subscribers'])
                state.update(phase='uploading', session=result['session'], offset=0)
            elif phase == 'uploading':
                result = remote('upload_status', session=state['session'], total=plan['video']['size'])
                if result.get('video_id'):
                    state.update(phase='processing', video_id=result['video_id'], offset=plan['video']['size'])
                else:
                    offset = result['offset']
                    require(0 <= offset < plan['video']['size'], 'Google returned an invalid resumable upload offset.')
                    result = write_step('upload_chunk', session=state['session'], file=plan['video'], offset=offset)
                    state['offset'] = result.get('offset', plan['video']['size'])
                    if result.get('video_id'):
                        state.update(phase='processing', video_id=result['video_id'])
            elif phase == 'processing':
                processing = video.get('processingDetails', {}).get('processingStatus')
                require(processing not in ('failed', 'terminated'), 'YouTube video processing failed. The publication remains private.')
                if processing == 'succeeded':
                    state['phase'] = 'thumbnail'
            elif phase == 'thumbnail':
                if plan['thumbnail']:
                    write_step('thumbnail', video_id=state['video_id'], file=plan['thumbnail'])
                state.update(phase='captions', caption_index=0, caption_ids=[])
            elif phase == 'captions':
                index = state['caption_index']
                if index >= len(plan['captions']):
                    state.update(phase='playlists', playlist_index=0, playlist_ids=[])
                else:
                    track = plan['captions'][index]
                    if state.get('caption_attempted') == index:
                        rows = remote('caption_status', video_id=state['video_id']).get('items', [])
                        matches = [r for r in rows if r.get('snippet', {}).get('language') == track['language'] and r.get('snippet', {}).get('name', '') == track['name']]
                        require(len(matches) <= 1, 'Caption result is ambiguous. Inspect the video in YouTube Studio; no duplicate track will be uploaded.')
                        if matches:
                            current = matches[0]
                            require(current['snippet'].get('status') != 'failed', 'YouTube caption processing failed. The video remains private.')
                            if current['snippet'].get('status') == 'serving' or track['is_draft']:
                                state['caption_ids'].append(current['id'])
                                state['caption_index'] += 1
                                state.pop('caption_attempted', None)
                    else:
                        write_step('caption', {'caption_attempted': index}, video_id=state['video_id'], **track)
            elif phase == 'playlists':
                index = state['playlist_index']
                if index >= len(plan['playlists']):
                    state['phase'] = 'finalize'
                else:
                    playlist_id = plan['playlists'][index]
                    playlist = remote('playlist_status', playlist_id=playlist_id).get('items', [])
                    require(len(playlist) == 1 and playlist[0].get('snippet', {}).get('channelId') == channel_id, 'The playlist does not belong to the selected channel.')
                    existing = remote('playlist_contains', playlist_id=playlist_id, video_id=state['video_id']).get('items', [])
                    if existing:
                        state['playlist_ids'].append(playlist_id)
                        state['playlist_index'] += 1
                        state.pop('playlist_attempted', None)
                    elif state.get('playlist_attempted') != index:
                        write_step('playlist_add', {'playlist_attempted': index}, playlist_id=playlist_id, video_id=state['video_id'])
            elif phase == 'finalize':
                if plan['thumbnail']:
                    require(video.get('contentDetails', {}).get('hasCustomThumbnail') is True, 'The custom cover is not confirmed by YouTube yet. The video remains private; check eligibility or retry its status later.')
                intended = plan['final_status']
                actual = video.get('status', {})
                for key, expected in plan['metadata']['snippet'].items():
                    actual_value = video.get('snippet', {}).get(key, [] if key == 'tags' else '')
                    if key == 'tags':
                        require(isinstance(actual_value, list) and all(isinstance(tag, str) for tag in actual_value), 'YouTube returned invalid tags. The video remains private.')
                        actual_value, expected = sorted(actual_value), sorted(expected)
                    require(same_snippet_value(key, actual_value, expected), 'YouTube metadata differs from the approved plan (' + key + '). Review it before release.')
                for part in ('paidProductPlacementDetails', 'localizations', 'recordingDetails'):
                    if part in plan['metadata']:
                        require(video.get(part) == plan['metadata'][part], 'YouTube metadata differs from the approved plan. Review it before release.')
                settings_match = all(actual.get(k, False if type(v) is bool else None) == v for k, v in intended.items() if k not in ('privacyStatus', 'publishAt'))
                released_schedule = ('publishAt' in intended and datetime.fromisoformat(intended['publishAt'].replace('Z', '+00:00')) <= datetime.now(timezone.utc) and actual.get('privacyStatus') == 'public')
                matched = settings_match and (released_schedule or actual.get('privacyStatus') == intended['privacyStatus'] and ('publishAt' not in intended or actual.get('publishAt') and timestamp(actual['publishAt']) == intended['publishAt']))
                if state.get('finalize_attempted') and matched:
                    state.update(phase='complete', receipt={'verified_status': actual.get('privacyStatus'), 'publish_at': actual.get('publishAt')})
                else:
                    validate_status(intended)
                    write_step('finalize', {'finalize_attempted': True}, video_id=state['video_id'], status=intended)
            else:
                raise PublicationError('Unknown publication phase; no write was attempted.')
            save()
        return self.status(channel_id, plan_id)


def validate_request(operation, token, args):
    if isinstance(operation, str) and operation in COL.FIELDS:
        return COL.validate(operation, token, args)
    fields = {'upload_start': {'metadata', 'file', 'notify_subscribers'}, 'upload_status': {'session', 'total'},
              'upload_chunk': {'session', 'file', 'offset'}, 'video_status': {'video_id'},
              'thumbnail': {'video_id', 'file'}, 'caption': {'video_id', 'file', 'language', 'name', 'is_draft'},
              'caption_status': {'video_id'}, 'finalize': {'video_id', 'status'},
              'playlist_status': {'playlist_id'}, 'playlist_contains': {'playlist_id', 'video_id'},
              'playlist_add': {'playlist_id', 'video_id'}, 'update_snippet': {'video_id', 'snippet', 'etag'},
              'caption_update': {'caption_id', 'file', 'etag'}, 'caption_download': {'caption_id'},
              'update_metadata': {'video_id', 'metadata', 'etag'},
              'channel_branding': {'channel_id'}, 'channel_description': {'channel_id', 'branding', 'etag'},
              'channel_banner': {'channel_id', 'file'},
              'comment_reply': {'channel_id', 'video_id', 'thread_id', 'parent_comment_id', 'reply_text', 'context_hash'},
              'comment_reply_status': {'reply_id'}}
    require(isinstance(operation, str) and operation in fields and isinstance(args, dict) and set(args) == fields[operation], 'Unapproved publication operation or fields.')
    require(isinstance(token, str) and 1 <= len(token) <= 8192 and '\r' not in token and '\n' not in token, 'Invalid publication bearer token.')
    if 'video_id' in args:
        require(isinstance(args['video_id'], str) and VIDEO_ID.fullmatch(args['video_id']), 'Invalid publication video ID.')
    if 'channel_id' in args:
        require(isinstance(args['channel_id'], str) and CHANNEL_ID.fullmatch(args['channel_id']), 'Invalid branding channel ID.')
    for key in ('thread_id', 'parent_comment_id', 'reply_id'):
        if key in args:
            require(isinstance(args[key], str) and COMMENT_ID.fullmatch(args[key]), 'Invalid comment identifier.')
    if operation == 'comment_reply':
        reply_text(args['reply_text'])
        require(isinstance(args['context_hash'], str) and re.fullmatch(r'[a-f0-9]{64}', args['context_hash']), 'Invalid reviewed comment context hash.')
    if operation == 'channel_description':
        value = args['branding']
        require(isinstance(value, dict) and 'description' in value and not set(value) - BRANDING_FIELDS,
                'Only reviewed writable channel branding fields may be preserved with a description update.')
        require(all(isinstance(item, str) and len(item) <= 4096 and '\x00' not in item for item in value.values()),
                'Invalid preserved channel branding value.')
        text(value['description'], 1000, 'channel description')
    if 'playlist_id' in args:
        require(isinstance(args['playlist_id'], str) and re.fullmatch(r'[A-Za-z0-9_-]{1,100}', args['playlist_id']), 'Invalid publication playlist ID.')
    if 'caption_id' in args:
        require(isinstance(args['caption_id'], str) and CAPTION_ID.fullmatch(args['caption_id']), 'Invalid caption track ID.')
    if operation == 'upload_start':
        validate_metadata(args['metadata'])
        require(type(args['notify_subscribers']) is bool, 'Invalid notification setting.')
    if operation == 'finalize':
        validate_status(args['status'])
    if operation == 'update_snippet':
        validate_metadata({'snippet': args['snippet'], 'status': {'privacyStatus': 'private'}})
    if operation == 'update_metadata':
        validate_edit_parts(args['metadata'])
    if 'etag' in args:
        require(isinstance(args['etag'], str) and re.fullmatch(r'(?:[A-Za-z0-9_+/=-]{1,250}|"[A-Za-z0-9_+/=-]{1,250}")', args['etag']), 'A valid current resource ETag is required.')
    if 'file' in args:
        value = args['file']
        require(isinstance(value, dict) and set(value) == {'name', 'size', 'sha256', 'mtime_ns', 'inode', 'mime'}, 'Invalid staged file descriptor.')
        require(isinstance(value['name'], str) and ASSET_NAME.fullmatch(value['name']) and '..' not in value['name'] and not value['name'].startswith('.'), 'Invalid staged asset filename.')
        require(all(type(value[k]) is int and value[k] >= 0 for k in ('size', 'mtime_ns', 'inode')) and value['size'] > 0, 'Invalid staged asset size or identity.')
        require(isinstance(value['sha256'], str) and re.fullmatch(r'[a-f0-9]{64}', value['sha256']), 'Invalid staged asset hash.')
        require(value['mime'] in ('application/octet-stream', 'image/png', 'image/jpeg'), 'Invalid staged asset content type.')
        if operation == 'channel_banner':
            require(value['mime'] in ('image/png', 'image/jpeg') and value['size'] <= 6 * 1024**2,
                    'Channel banners must be JPEG or PNG and at most 6 MiB.')
    if operation == 'caption':
        require(isinstance(args['language'], str) and LANGUAGE.fullmatch(args['language']) and type(args['is_draft']) is bool, 'Invalid caption language or visibility.')
        text(args['name'], 150, 'caption name')
    if operation == 'upload_status':
        require(type(args['total']) is int and 0 < args['total'] <= 256 * 1024**3, 'Invalid resumable upload size.')
    if operation == 'upload_chunk':
        require(type(args['offset']) is int and 0 <= args['offset'] < args['file']['size'] and args['offset'] % (256 * 1024) == 0, 'Invalid resumable upload offset.')
    if 'session' in args:
        session_target(args['session'])


def session_target(session):
    require(isinstance(session, str) and len(session) <= 8192, 'Invalid upload session.')
    parsed = urlsplit(session)
    query = parse_qs(parsed.query)
    require(parsed.scheme == 'https' and parsed.hostname == 'www.googleapis.com' and parsed.port in (None, 443) and not parsed.username and not parsed.password and not parsed.fragment, 'Unapproved resumable upload destination.')
    require(parsed.path in ('/upload/youtube/v3/videos', '/resumable/upload/youtube/v3/videos') and set(query) <= {'upload_id', 'uploadType', 'part', 'notifySubscribers'}, 'Unapproved resumable upload path or parameters.')
    require('upload_id' in query and all(len(v) == 1 for v in query.values()) and re.fullmatch(r'[A-Za-z0-9_.~-]{1,4096}', query['upload_id'][0]), 'Invalid resumable upload identifier.')
    require(query.get('uploadType', ['resumable']) == ['resumable'], 'Invalid resumable upload type.')
    if 'part' in query:
        require(set(query['part'][0].split(',')) <= {'snippet', 'status', 'paidProductPlacementDetails', 'localizations', 'recordingDetails'}, 'Unapproved resumable upload metadata part.')
    require('notifySubscribers' not in query or query['notifySubscribers'][0] in ('true', 'false'), 'Invalid resumable notification field.')
    return parsed.path + '?' + parsed.query


def read_asset_bytes(uploads, expected, *, offset=0, length=None):
    fd = os.open(uploads / expected['name'], os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, 'rb') as handle:
        info = os.fstat(handle.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077, 'Unsafe staged asset file.')
        require((info.st_size, info.st_mtime_ns, info.st_ino) == (expected['size'], expected['mtime_ns'], expected['inode']), 'Asset changed before its transfer.')
        handle.seek(offset)
        data = handle.read(length) if length is not None else handle.read()
        require((info.st_size, info.st_mtime_ns) == (os.fstat(handle.fileno()).st_size, os.fstat(handle.fileno()).st_mtime_ns), 'Asset changed during its transfer.')
    if offset == 0 and len(data) == expected['size']:
        require(hashlib.sha256(data).hexdigest() == expected['sha256'], 'Asset content changed before transfer.')
    return data


def handle_request(operation, token, args, uploads, connection):
    """Broker-only transport. No redirects, generic endpoints, credential-file reads, or subprocesses."""
    validate_request(operation, token, args)

    def request(method, path, *, query=None, data=None, headers=None, resumable=False):
        target = path + ('?' + urlencode(query) if query else '')
        request_headers = {'Authorization': 'Bearer ' + token, 'Accept': 'application/json', **(headers or {})}
        if isinstance(data, dict):
            data = json.dumps(data).encode()
            request_headers['Content-Type'] = 'application/json; charset=UTF-8'
        conn = connection()
        try:
            conn.request(method, target, body=data, headers=request_headers)
            response = conn.getresponse()
            body = response.read(8 * 1024 * 1024 + 1)
            require(len(body) <= 8 * 1024 * 1024, 'Publication response exceeded the local size limit.')
            if resumable and response.status == 308:
                received = response.getheader('Range')
                require(received is None or re.fullmatch(r'bytes=0-\d+', received), 'Invalid Google upload range.')
                return {'offset': int(received.split('-')[1]) + 1 if received else 0}
            if method == 'DELETE' and operation == COL.DELETE_OP:
                if response.status == 204 and not body:
                    return {'acknowledged': True}
                if response.status in (400, 401, 403, 404, 409, 412, 422):
                    raise COL.Rejected('Playlist deletion rejected (HTTP ' + str(response.status) + '). Review again.')
                raise PublicationError('Deletion response unconfirmed. Read the original deletion status only.')
            if response.status == 204 and method == 'DELETE' and operation in ('collection_remove', 'collection_remove_section'):
                return {}
            if response.status not in (200, 201):
                if operation in COL.WRITE_OPS and response.status in (400, 401, 403, 404, 409, 412, 422):
                    raise COL.Rejected('Google declined this collection step (HTTP ' + str(response.status) + '). Check Studio and review the requested change.')
                code = video_error_code(operation, args, response.status, body)
                if code:
                    raise VideoWriteBlocked(code, args['video_id'])
                raise PublicationError('Google publication request returned HTTP ' + str(response.status) + '. No provider payload was logged.')
            if operation == 'upload_start':
                location = response.getheader('Location')
                session_target(location)
                return {'session': location}
            if operation == 'caption_download':
                return {'caption_text': body.decode('utf-8-sig')}
            result = json.loads(body) if body else {}
            if resumable:
                require(isinstance(result.get('id'), str) and VIDEO_ID.fullmatch(result['id']), 'Google did not return a completed video ID.')
                return {'video_id': result['id']}
            return result
        finally:
            conn.close()

    if operation in COL.FIELDS:
        return COL.transfer(request, operation, token, args)
    if operation == 'comment_reply':
        identities = request('GET', '/youtube/v3/channels', query={'part': 'id,snippet', 'mine': 'true'}).get('items', [])
        videos = request('GET', '/youtube/v3/videos', query={'part': 'id,snippet', 'id': args['video_id']}).get('items', [])
        threads = request('GET', '/youtube/v3/commentThreads', query={'part': 'snippet', 'id': args['thread_id'], 'textFormat': 'plainText'}).get('items', [])
        require(len(identities) == len(videos) == len(threads) == 1 and
                videos[0].get('snippet', {}).get('channelId') == args['channel_id'], 'The reply channel/video/thread could not be verified.')
        video = {'video_id': videos[0].get('id'), 'title': videos[0].get('snippet', {}).get('title', '')}
        snapshot = reply_snapshot(args['channel_id'], args['video_id'], args['thread_id'], identities[0], video, threads[0])
        require(snapshot['parent_comment']['comment_id'] == args['parent_comment_id'] and content_hash(snapshot) == args['context_hash'],
                'The original comment changed before transfer. No reply was posted.')
        return request('POST', '/youtube/v3/comments', query={'part': 'snippet'},
                       data={'snippet': {'parentId': args['parent_comment_id'], 'textOriginal': args['reply_text']}})
    if operation == 'comment_reply_status':
        return request('GET', '/youtube/v3/comments', query={'part': 'snippet', 'id': args['reply_id'], 'textFormat': 'plainText'})
    if operation == 'channel_branding':
        result = request('GET', '/youtube/v3/channels', query={'part': BRANDING_PARTS, 'mine': 'true'})
        rows = result.get('items', [])
        require(len(rows) == 1 and rows[0].get('id') == args['channel_id'], 'The access token does not belong to the selected channel.')
        return result
    if operation == 'channel_description':
        etag = args['etag'] if args['etag'].startswith('"') else '"' + args['etag'] + '"'
        return request('PUT', '/youtube/v3/channels', query={'part': 'brandingSettings'},
                       data={'id': args['channel_id'], 'brandingSettings': {'channel': args['branding']}},
                       headers={'If-Match': etag})
    if operation == 'channel_banner':
        value = asset(uploads, args['file']['name'], kind='banner', expected=args['file'])
        return request('POST', '/upload/youtube/v3/channelBanners/insert',
                       query={'channelId': args['channel_id'], 'uploadType': 'media'},
                       data=read_asset_bytes(uploads, value), headers={'Content-Type': value['mime']})
    if operation == 'upload_start':
        value = asset(uploads, args['file']['name'], kind='video', expected=args['file'])
        return request('POST', '/upload/youtube/v3/videos', query={'uploadType': 'resumable', 'part': ','.join(args['metadata']), 'notifySubscribers': str(args['notify_subscribers']).lower()},
                       data=args['metadata'], headers={'X-Upload-Content-Length': str(value['size']), 'X-Upload-Content-Type': value['mime']})
    if operation == 'upload_status':
        return request('PUT', session_target(args['session']), data=b'', headers={'Content-Range': 'bytes */' + str(args['total']), 'Content-Length': '0'}, resumable=True)
    if operation == 'upload_chunk':
        value = asset(uploads, args['file']['name'], kind='video', expected=args['file'], full_hash=False)
        chunk = read_asset_bytes(uploads, value, offset=args['offset'], length=min(CHUNK_BYTES, value['size'] - args['offset']))
        require(bool(chunk), 'The upload chunk is empty.')
        return request('PUT', session_target(args['session']), data=chunk, headers={'Content-Type': value['mime'], 'Content-Range': 'bytes %s-%s/%s' % (args['offset'], args['offset'] + len(chunk) - 1, value['size'])}, resumable=True)
    if operation == 'thumbnail':
        value = asset(uploads, args['file']['name'], kind='thumbnail', expected=args['file'])
        data = read_asset_bytes(uploads, value)
        return request('POST', '/upload/youtube/v3/thumbnails/set', query={'videoId': args['video_id'], 'uploadType': 'media'}, data=data, headers={'Content-Type': value['mime']})
    if operation == 'caption':
        value = asset(uploads, args['file']['name'], kind='caption', expected=args['file'])
        boundary = 'youtube_mcp_' + value['sha256']
        metadata = {'snippet': {'videoId': args['video_id'], 'language': args['language'], 'name': args['name'], 'isDraft': args['is_draft']}}
        data = ('--' + boundary + '\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n' + json.dumps(metadata) + '\r\n--' + boundary + '\r\nContent-Type: application/octet-stream\r\n\r\n').encode() + read_asset_bytes(uploads, value) + ('\r\n--' + boundary + '--\r\n').encode()
        return request('POST', '/upload/youtube/v3/captions', query={'part': 'snippet', 'uploadType': 'multipart'}, data=data, headers={'Content-Type': 'multipart/related; boundary=' + boundary})
    if operation == 'caption_update':
        value = asset(uploads, args['file']['name'], kind='caption', expected=args['file'])
        boundary = 'youtube_mcp_' + value['sha256']
        data = ('--' + boundary + '\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n' + json.dumps({'id': args['caption_id']}) + '\r\n--' + boundary + '\r\nContent-Type: application/octet-stream\r\n\r\n').encode() + read_asset_bytes(uploads, value) + ('\r\n--' + boundary + '--\r\n').encode()
        etag = args['etag'] if args['etag'].startswith('"') else '"' + args['etag'] + '"'
        return request('PUT', '/upload/youtube/v3/captions', query={'part': 'id', 'uploadType': 'multipart'}, data=data,
                       headers={'Content-Type': 'multipart/related; boundary=' + boundary, 'If-Match': etag})
    if operation == 'caption_download':
        return request('GET', '/youtube/v3/captions/' + args['caption_id'], query={'tfmt': 'vtt'})
    if operation == 'video_status':
        return request('GET', '/youtube/v3/videos', query={'part': 'id,snippet,status,processingDetails,contentDetails,paidProductPlacementDetails,localizations,recordingDetails', 'id': args['video_id']})
    if operation == 'caption_status':
        return request('GET', '/youtube/v3/captions', query={'part': 'snippet', 'videoId': args['video_id']})
    if operation == 'finalize':
        return request('PUT', '/youtube/v3/videos', query={'part': 'status'}, data={'id': args['video_id'], 'status': args['status']})
    if operation == 'update_snippet':
        etag = args['etag']
        if not etag.startswith('"'):
            etag = '"' + etag + '"'
        return request('PUT', '/youtube/v3/videos', query={'part': 'snippet'},
            data={'id': args['video_id'], 'snippet': args['snippet']}, headers={'If-Match': etag})
    if operation == 'playlist_status':
        return request('GET', '/youtube/v3/playlists', query={'part': 'snippet', 'id': args['playlist_id']})
    if operation == 'update_metadata':
        etag = args['etag'] if args['etag'].startswith('"') else '"' + args['etag'] + '"'
        return request('PUT', '/youtube/v3/videos', query={'part': ','.join(sorted(args['metadata']))},
                       data={'id': args['video_id'], **args['metadata']}, headers={'If-Match': etag})
    if operation == 'playlist_contains':
        return request('GET', '/youtube/v3/playlistItems', query={'part': 'contentDetails', 'playlistId': args['playlist_id'], 'videoId': args['video_id'], 'maxResults': 1})
    if operation == 'playlist_add':
        return request('POST', '/youtube/v3/playlistItems', query={'part': 'snippet'}, data={'snippet': {'playlistId': args['playlist_id'], 'resourceId': {'kind': 'youtube#video', 'videoId': args['video_id']}}})
    raise PublicationError('Unapproved publication operation.')
