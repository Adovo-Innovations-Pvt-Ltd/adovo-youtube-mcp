"""Publication validation and interrupted-job tests using fake files/tokens/Google responses only."""
import copy
from datetime import datetime, timedelta, timezone
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('publication_test_server', ROOT / 'youtube_mcp.py')
yt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(yt)
pub = yt.PUB
CHANNEL = 'UC' + 'a' * 22
OTHER = 'UC' + 'b' * 22
VIDEO = 'v' * 11
SESSION = 'https://www.googleapis.com/upload/youtube/v3/videos?upload_id=FAKE_SESSION&uploadType=resumable'


class FakeGoogle:
    def confirm_write(self, operation, token, args, channel_id, plan_id, confirmation_hash):
        self.approvals.append(operation)

    def __init__(self):
        self.approvals = []
        self.operations = []
        self.uploaded = False
        self.final_status = {'privacyStatus': 'private'}
        self.thumbnail = False
        self.caption = False
        self.playlist = False
        self.caption_failed = False
        self.processing = 'succeeded'
        self.channel_id = CHANNEL
        self.etag = '"version-1"'
        self.update_reply_lost = False
        self.add_audio_default = False
        self.track = {'id': 'EXISTING_TRACK', 'etag': '"caption-v1"', 'snippet': {'videoId': VIDEO,
                      'trackKind': 'standard', 'language': 'en', 'name': 'English', 'isDraft': False, 'status': 'serving'}}
        self.caption_text = '1\n00:00:00,000 --> 00:00:01,000\nOriginal captions.\n'
        self.asset_reply_lost = False
        self.echo_default_localization = False

    def request(self, *args, **kwargs):
        return {'items': [{'id': self.channel_id}]}

    def publication(self, operation, token, args):
        pub.validate_request(operation, token, args)
        self.operations.append((operation, copy.deepcopy(args)))
        if operation == 'upload_start':
            self.metadata = copy.deepcopy(args['metadata'])
            self.final_status = copy.deepcopy(self.metadata['status'])
            return {'session': SESSION}
        if operation == 'upload_status':
            return {'video_id': VIDEO} if self.uploaded else {'offset': 0}
        if operation == 'upload_chunk':
            self.uploaded = True
            return {'video_id': VIDEO}
        if operation == 'video_status':
            result = {'items': [{**self.metadata, 'id': VIDEO, 'etag': self.etag, 'snippet': {**self.metadata['snippet'], 'channelId': self.channel_id}, 'status': self.final_status,
                               'processingDetails': {'processingStatus': self.processing},
                               'contentDetails': {'hasCustomThumbnail': self.thumbnail}}]}
            if self.echo_default_localization:
                language = self.metadata['snippet']['defaultLanguage']
                result['items'][0]['localizations'] = {**copy.deepcopy(self.metadata.get('localizations', {})), language: {key: self.metadata['snippet'][key] for key in ('title', 'description')}}
            return result
        if operation == 'thumbnail':
            self.thumbnail = True
            if self.asset_reply_lost:
                raise pub.PublicationError('Simulated lost thumbnail response')
            return {'items': [{}]}
        if operation == 'caption_download':
            return {'caption_text': self.caption_text}
        if operation == 'caption_update':
            if args['etag'] != self.track['etag']:
                raise pub.PublicationError('HTTP 412')
            self.caption_text = pub.read_asset_bytes(self.uploads, args['file']).decode('utf-8-sig')
            self.track['etag'] = '"caption-v2"'
            if self.asset_reply_lost:
                raise pub.PublicationError('Simulated lost caption response')
            return copy.deepcopy(self.track)
        if operation == 'caption':
            self.caption = True
            return {'id': 'FAKE_CAPTION'}
        if operation == 'caption_status':
            if self.caption == 'existing':
                return {'items': [copy.deepcopy(self.track)]}
            return {'items': [{'id': 'FAKE_CAPTION', 'snippet': {'language': 'en', 'name': 'English',
                              'status': 'failed' if self.caption_failed else 'serving'}}]} if self.caption else {'items': []}
        if operation == 'playlist_status':
            return {'items': [{'snippet': {'channelId': CHANNEL}}]}
        if operation == 'playlist_contains':
            return {'items': [{}]} if self.playlist else {'items': []}
        if operation == 'playlist_add':
            self.playlist = True
            return {'id': 'FAKE_PLAYLIST_ITEM'}
        if operation == 'finalize':
            self.final_status = copy.deepcopy(args['status'])
            return {'id': VIDEO, 'status': self.final_status}
        if operation == 'update_snippet':
            if args['etag'] != self.etag:
                raise pub.PublicationError('Google publication request returned HTTP 412. No provider payload was logged.')
            self.metadata['snippet'] = copy.deepcopy(args['snippet'])
            if self.add_audio_default:
                self.metadata['snippet'].setdefault('defaultAudioLanguage', 'en-US')
            self.etag = '"version-2"'
            if self.update_reply_lost:
                raise pub.PublicationError('Simulated lost response after the write')
            return {'id': VIDEO}
        if operation == 'update_metadata':
            if args['etag'] != self.etag:
                raise pub.PublicationError('Google publication request returned HTTP 412. No provider payload was logged.')
            for part, value in args['metadata'].items():
                if part == 'status':
                    preserved = {k: v for k, v in self.final_status.items() if k == 'containsSyntheticMedia' and k not in value}
                    self.final_status = {**copy.deepcopy(value), **preserved}
                else:
                    self.metadata[part] = copy.deepcopy(value)
            self.etag = '"metadata-v2"'
            if self.update_reply_lost:
                raise pub.PublicationError('Simulated lost metadata response after the write')
            return {'id': VIDEO, **copy.deepcopy(args['metadata'])}
        raise AssertionError(operation)


class PublicationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.private = self.root / '.private'
        self.uploads = self.root / 'uploads'
        self.private.mkdir(mode=0o700)
        self.uploads.mkdir(mode=0o700)
        self.private_patch = patch.object(yt, 'PRIVATE', self.private)
        self.private_patch.start()
        self.sleep_patch = patch.object(pub.time, 'sleep')
        self.sleep_patch.start()
        self.google = FakeGoogle()
        self.youtube = Mock()
        self.youtube.google = self.google
        self.youtube.channel.return_value = {'channel_id': CHANNEL, 'title': 'Fake channel'}
        self.youtube.access_token.return_value = 'FAKE_BEARER'
        self.publisher = pub.Publisher(self.youtube, self.private, self.uploads, yt.private_read, yt.private_write)
        yt.private_write(self.private / (CHANNEL + '.json'), {'scopes': sorted(yt.PUBLISH_SCOPES)})
        self.manifest = {'publication_id': 'EP001', 'video': 'video.mp4', 'thumbnail': 'cover.png',
                         'captions': [{'file': 'english.srt', 'language': 'en', 'name': 'English'}],
                         'title': 'A reviewed title', 'description': 'Reviewed description.', 'tags': ['two words', 'tag'],
                         'hashtags': ['Example'], 'category_id': '22', 'language': 'en', 'audio_language': 'en',
                         'privacy': 'public', 'made_for_kids': False, 'paid_promotion': False, 'synthetic_media': True,
                         'playlists': ['PL_FAKE'], 'notify_subscribers': False,
                         'localizations': {'fr': {'title': 'Titre', 'description': 'Description'}}}
        self.file('video.mp4', b'FAKE_VIDEO_BYTES')
        self.file('cover.png', b'\x89PNG\r\n\x1a\nFAKE_IMAGE')
        self.file('english.srt', b'1\n00:00:00,000 --> 00:00:01,000\nFake caption.\n')

    def tearDown(self):
        self.sleep_patch.stop()
        self.private_patch.stop()
        self.tmp.cleanup()

    def file(self, name, data):
        path = self.uploads / name
        path.write_bytes(data)
        path.chmod(0o600)
        return path

    def prepare(self):
        self.file('manifest.json', json.dumps(self.manifest).encode())
        return self.publisher.prepare(CHANNEL, 'manifest.json')

    def advance(self, plan):
        return self.publisher.advance(CHANNEL, plan['plan_id'], plan['confirmation_hash'])

    def test_prepare_is_private_and_preserves_metadata(self):
        plan = self.prepare()
        self.assertEqual(self.google.operations, [])
        review = plan['review']
        self.assertEqual(review['metadata']['status']['privacyStatus'], 'private')
        self.assertEqual(review['final_status']['privacyStatus'], 'public')
        self.assertEqual(review['metadata']['snippet']['tags'], self.manifest['tags'])
        self.assertEqual(review['metadata']['snippet']['description'], 'Reviewed description.\n\n#Example')
        self.assertEqual(review['metadata']['localizations'], self.manifest['localizations'])
        self.assertNotIn(str(self.root), json.dumps(plan))

    def test_declining_upload_leaves_the_plan_unsent(self):
        plan = self.prepare()
        with patch.object(self.google, 'confirm_write', side_effect=yt.SafeError('Declined')):
            with self.assertRaises(yt.SafeError):
                self.advance(plan)
        self.assertEqual(self.google.operations, [])
        self.assertEqual(self.publisher.status(CHANNEL, plan['plan_id'])['phase'], 'prepared')

    def test_complete_workflow_never_reuploads_and_hides_session_and_tokens(self):
        plan = self.prepare()
        for _ in range(20):
            result = self.advance(plan)
            if result['phase'] == 'complete':
                break
        self.assertEqual(result['phase'], 'complete')
        self.assertEqual(self.google.approvals, ['upload_start', 'upload_chunk', 'thumbnail',
                                                'caption', 'playlist_add', 'finalize'])
        operations = [operation for operation, args in self.google.operations]
        self.assertEqual(operations.count('upload_start'), 1)
        self.assertEqual(operations.count('upload_chunk'), 1)
        self.assertLess(operations.index('caption'), operations.index('finalize'))
        self.assertLess(operations.index('thumbnail'), operations.index('finalize'))
        self.assertLess(operations.index('playlist_add'), operations.index('finalize'))
        self.assertEqual(result['receipt']['verified_status'], 'public')
        self.assertNotIn('FAKE_SESSION', json.dumps(result))
        self.assertNotIn('FAKE_BEARER', json.dumps(result))
        calls = len(self.google.operations)
        self.advance(plan)
        self.assertEqual(len(self.google.operations), calls)

    def test_confirmation_channel_and_modified_asset_block_before_transfer(self):
        plan = self.prepare()
        with self.assertRaises(pub.PublicationError):
            self.publisher.advance(CHANNEL, plan['plan_id'], '0' * 64)
        with self.assertRaises(pub.PublicationError):
            self.publisher.advance(OTHER, plan['plan_id'], plan['confirmation_hash'])
        self.file('video.mp4', b'CHANGED')
        with self.assertRaises(pub.PublicationError):
            self.advance(plan)
        self.assertEqual(self.google.operations, [])

    def test_readonly_token_and_wrong_token_owner_block_media(self):
        plan = self.prepare()
        yt.private_write(self.private / (CHANNEL + '.json'), {'scopes': sorted(yt.SCOPES)})
        with self.assertRaises(pub.PublicationError):
            self.advance(plan)
        yt.private_write(self.private / (CHANNEL + '.json'), {'scopes': sorted(yt.PUBLISH_SCOPES)})
        self.google.channel_id = OTHER
        with self.assertRaises(pub.PublicationError):
            self.advance(plan)
        self.assertEqual(self.google.operations, [])

    def test_processing_and_caption_failure_keep_video_private(self):
        plan = self.prepare()
        self.advance(plan)
        self.advance(plan)
        self.google.processing = 'processing'
        self.assertEqual(self.advance(plan)['phase'], 'processing')
        self.google.processing = 'succeeded'
        self.advance(plan)
        self.advance(plan)
        self.advance(plan)
        self.google.caption_failed = True
        with self.assertRaises(pub.PublicationError):
            self.advance(plan)
        self.assertEqual(self.google.final_status['privacyStatus'], 'private')
        self.assertNotIn('finalize', [operation for operation, args in self.google.operations])

    def test_interrupted_completed_upload_recovers_without_duplicate(self):
        plan = self.prepare()
        self.advance(plan)
        self.google.uploaded = True
        self.assertEqual(self.advance(plan)['phase'], 'processing')
        self.assertEqual([o for o, a in self.google.operations].count('upload_start'), 1)
        self.assertNotIn('upload_chunk', [o for o, a in self.google.operations])

    def test_started_publication_cannot_be_replaced_with_changed_metadata(self):
        plan = self.prepare()
        self.advance(plan)
        self.manifest['title'] = 'Changed title'
        with self.assertRaises(pub.PublicationError):
            self.prepare()

    def test_future_schedule_is_normalized_and_past_or_naive_dates_fail(self):
        future = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
        self.manifest.update(privacy='private', publish_at=future)
        plan = self.prepare()
        self.assertTrue(plan['review']['final_status']['publishAt'].endswith('Z'))
        for invalid in ['2020-01-01T12:00:00Z', '2099-01-01T12:00:00']:
            self.manifest['publish_at'] = invalid
            with self.assertRaises(pub.PublicationError):
                self.prepare()

    def test_metadata_change_blocks_release(self):
        plan = self.prepare()
        for _ in range(20):
            result = self.advance(plan)
            if result['phase'] == 'finalize':
                break
        self.google.metadata['snippet']['tags'] = ['unapproved']
        with self.assertRaises(pub.PublicationError):
            self.advance(plan)
        self.assertEqual(self.google.final_status['privacyStatus'], 'private')

    def test_youtube_tag_reordering_keeps_approved_tags_and_allows_release(self):
        plan = self.prepare()
        for _ in range(20):
            result = self.advance(plan)
            if result['phase'] == 'finalize':
                break
        self.google.metadata['snippet']['tags'].reverse()
        self.advance(plan)
        result = self.advance(plan)
        self.assertEqual(result['phase'], 'complete')
        self.assertEqual(result['receipt']['verified_status'], 'public')

    def test_scheduled_release_is_recognized_after_an_interruption(self):
        self.manifest.update(privacy='private', publish_at=(datetime.now(timezone.utc) + timedelta(days=1)).isoformat())
        plan = self.prepare()
        for _ in range(20):
            result = self.advance(plan)
            if result['phase'] == 'finalize':
                break
        self.advance(plan)
        self.google.final_status['privacyStatus'] = 'public'
        self.google.final_status.pop('publishAt')
        real_datetime = datetime
        with patch.object(pub, 'datetime') as clock:
            clock.fromisoformat.side_effect = real_datetime.fromisoformat
            clock.now.return_value = real_datetime.now(timezone.utc) + timedelta(days=2)
            self.assertEqual(self.advance(plan)['phase'], 'complete')
        self.assertEqual([o for o, a in self.google.operations].count('finalize'), 1)

    def test_tag_limit_unknown_fields_and_untimed_captions_fail(self):
        for change in [{'tags': ['a' * 499, 'b']}, {'unrelated_private_field': 'MUST_NOT_SEND'}]:
            original = copy.deepcopy(self.manifest)
            self.manifest.update(change)
            with self.assertRaises(pub.PublicationError):
                self.prepare()
            self.manifest = original
        self.file('english.srt', b'Untimed transcript only')
        with self.assertRaises(pub.PublicationError):
            self.prepare()

    def test_symlinks_and_nonprivate_assets_are_rejected(self):
        path = self.uploads / 'video.mp4'
        path.unlink()
        path.symlink_to(self.uploads / 'english.srt')
        with self.assertRaises(pub.PublicationError):
            self.prepare()
        path.unlink()
        self.file('video.mp4', b'FAKE').chmod(0o644)
        with self.assertRaises(pub.PublicationError):
            self.prepare()

    def test_sessions_cannot_redirect_or_exfiltrate_to_unapproved_endpoints(self):
        self.assertIn('FAKE_SESSION', pub.session_target(SESSION))
        for session in ['https://evil.example/upload?upload_id=x', 'http://www.googleapis.com/upload/youtube/v3/videos?upload_id=x',
                        'https://www.googleapis.com/youtube/v3/videos?upload_id=x', SESSION + '&access_token=SECRET',
                        'https://www.googleapis.com/upload/youtube/v3/videos?upload_id=x&part=unapproved']:
            with self.assertRaises(pub.PublicationError):
                pub.session_target(session)
        with self.assertRaises(pub.PublicationError):
            pub.validate_request('delete', 'FAKE', {})

    def test_http_range_resume_and_provider_error_redaction(self):
        response = Mock(status=308)
        response.read.return_value = b''
        response.getheader.return_value = 'bytes=0-262143'
        connection = Mock()
        connection.getresponse.return_value = response
        result = pub.handle_request('upload_status', 'FAKE', {'session': SESSION, 'total': 524288}, self.uploads, lambda: connection)
        self.assertEqual(result['offset'], 262144)
        response.status = 403
        response.read.return_value = b'{"error":"SECRET_ECHO"}'
        with self.assertRaises(pub.PublicationError) as error:
            pub.handle_request('upload_status', 'FAKE', {'session': SESSION, 'total': 524288}, self.uploads, lambda: connection)
        self.assertNotIn('SECRET_ECHO', str(error.exception))

    def test_exact_scope_upgrade_keeps_legacy_readers_and_rejects_revenue(self):
        yt.check_scopes(yt.SCOPES)
        yt.check_scopes(yt.PUBLISH_SCOPES, publishing=True)
        yt.check_scopes(yt.PUBLISH_SCOPES | yt.SCOPES, publishing=True)
        with self.assertRaises(yt.SafeError):
            yt.check_scopes(yt.SCOPES, publishing=True)
        with self.assertRaises(yt.SafeError):
            yt.check_scopes(yt.PUBLISH_SCOPES | {'https://www.googleapis.com/auth/yt-analytics-monetary.readonly'}, publishing=True)

    def update_fixture(self):
        self.google.metadata = {'snippet': {'title': 'Original title', 'description': 'Original description',
            'categoryId': '28', 'tags': ['second tag', 'first'], 'defaultLanguage': 'en', 'defaultAudioLanguage': 'en'}}
        self.google.final_status = {'privacyStatus': 'private', 'license': 'youtube', 'embeddable': False,
            'publicStatsViewable': False, 'selfDeclaredMadeForKids': False, 'containsSyntheticMedia': False}
        self.youtube.publisher = self.publisher
        return self.publisher.prepare_update(CHANNEL, VIDEO, title='Updated title', description='Updated description')

    def apply_update(self, plan, **changes):
        return self.publisher.apply_update(changes.get('channel_id', CHANNEL), plan['plan_id'],
            changes.get('confirmation_hash', plan['confirmation_hash']))

    def test_update_preview_preserves_metadata_and_writes_nothing_to_google(self):
        plan = self.update_fixture()
        self.assertEqual(plan['review']['changed_fields'], ['title', 'description'])
        self.assertEqual(plan['review']['before']['snippet']['title'], 'Original title')
        self.assertEqual(plan['review']['after']['snippet']['title'], 'Updated title')
        for field in ('tags', 'categoryId', 'defaultLanguage', 'defaultAudioLanguage'):
            self.assertEqual(plan['review']['before']['snippet'][field], plan['review']['after']['snippet'][field])
        self.assertEqual(plan['review']['before']['status'], plan['review']['after']['status'])
        self.assertEqual([operation for operation, _ in self.google.operations], ['video_status'])
        self.assertNotIn('FAKE_BEARER', json.dumps(plan))

    def test_update_apply_and_repeat_change_only_the_approved_video_snippet_once(self):
        plan = self.update_fixture()
        original_status = copy.deepcopy(self.google.final_status)
        result = self.apply_update(plan)
        self.assertEqual(result['phase'], 'complete')
        self.assertEqual(result['receipt']['title'], 'Updated title')
        self.assertEqual(result['receipt']['description'], 'Updated description')
        self.assertEqual(self.google.final_status, original_status)
        self.assertEqual(self.google.metadata['snippet'], plan['review']['after']['snippet'])
        operations = len(self.google.operations)
        self.assertEqual(self.apply_update(plan), result)
        self.assertEqual(len(self.google.operations), operations)
        self.assertEqual([operation for operation, _ in self.google.operations].count('update_snippet'), 1)

    def test_update_title_only_and_empty_description_preserve_unrequested_fields(self):
        self.update_fixture()
        title = self.publisher.prepare_update(CHANNEL, VIDEO, title='Only title')
        self.assertEqual(title['review']['after']['snippet']['description'], 'Original description')
        self.apply_update(title)
        description = self.publisher.prepare_update(CHANNEL, VIDEO, description='')
        self.apply_update(description)
        self.assertEqual(self.google.metadata['snippet']['title'], 'Only title')
        self.assertEqual(self.google.metadata['snippet']['description'], '')

    def test_update_validation_rejects_missing_changes_invalid_titles_and_utf8_overflow(self):
        self.update_fixture()
        for args in ({}, {'title': ''}, {'title': '<invalid>'}, {'title': 'a' * 101}, {'description': '\x00'}, {'description': '界' * 1667}):
            with self.subTest(args=list(args)):
                with self.assertRaises(pub.PublicationError):
                    self.publisher.prepare_update(CHANNEL, VIDEO, **args)
        self.assertNotIn('update_snippet', [operation for operation, _ in self.google.operations])

    def test_update_stale_preview_does_not_overwrite_intervening_changes(self):
        plan = self.update_fixture()
        original_snippet = copy.deepcopy(self.google.metadata['snippet'])
        original_status = copy.deepcopy(self.google.final_status)
        for field, value in [('title', 'Someone else edited this'), ('description', 'Changed elsewhere'),
                             ('tags', ['new']), ('categoryId', '22'), ('defaultLanguage', 'fr'), ('privacyStatus', 'public')]:
            self.google.metadata['snippet'] = copy.deepcopy(original_snippet)
            self.google.final_status = copy.deepcopy(original_status)
            (self.google.final_status if field == 'privacyStatus' else self.google.metadata['snippet'])[field] = value
            with self.subTest(field=field):
                with self.assertRaises(pub.PublicationError):
                    self.apply_update(plan)
        self.assertNotIn('update_snippet', [operation for operation, _ in self.google.operations])

    def test_update_confirmation_ownership_and_readonly_grants_block_writes(self):
        plan = self.update_fixture()
        for changes in ({'channel_id': OTHER}, {'confirmation_hash': '0' * 64}):
            with self.assertRaises(pub.PublicationError):
                self.apply_update(plan, **changes)
        yt.private_write(self.private / (CHANNEL + '.json'), {'scopes': sorted(yt.SCOPES)})
        with self.assertRaises(pub.PublicationError):
            self.apply_update(plan)
        yt.private_write(self.private / (CHANNEL + '.json'), {'scopes': sorted(yt.PUBLISH_SCOPES)})
        self.google.channel_id = OTHER
        with self.assertRaises(pub.PublicationError):
            self.apply_update(plan)
        with self.assertRaises(pub.PublicationError):
            self.publisher.prepare_update(CHANNEL, VIDEO, title='Wrong owner')
        self.assertNotIn('update_snippet', [operation for operation, _ in self.google.operations])

    def test_update_recovers_a_lost_reply_without_repeating_the_write(self):
        plan = self.update_fixture()
        self.google.update_reply_lost = True
        with self.assertRaises(pub.PublicationError):
            self.apply_update(plan)
        self.google.update_reply_lost = False
        self.assertEqual(self.apply_update(plan)['phase'], 'complete')
        self.assertEqual([operation for operation, _ in self.google.operations].count('update_snippet'), 1)

    def test_update_noop_does_not_issue_a_write(self):
        self.update_fixture()
        plan = self.publisher.prepare_update(CHANNEL, VIDEO, title='Original title')
        self.assertEqual(plan['review']['changed_fields'], [])
        self.assertEqual(self.apply_update(plan)['phase'], 'complete')
        self.assertNotIn('update_snippet', [operation for operation, _ in self.google.operations])

    def test_update_transport_is_conditional_snippet_only_and_redacts_provider_errors(self):
        plan = self.update_fixture()
        response = Mock(status=200)
        response.read.return_value = json.dumps({'id': VIDEO}).encode()
        connection = Mock()
        connection.getresponse.return_value = response
        arguments = {'video_id': VIDEO, 'snippet': plan['review']['after']['snippet'], 'etag': '"version-1"'}
        pub.handle_request('update_snippet', 'FAKE', arguments, self.uploads, lambda: connection)
        call = connection.request.call_args
        self.assertEqual(call.args, ('PUT', '/youtube/v3/videos?part=snippet'))
        self.assertEqual(call.kwargs['headers']['If-Match'], '"version-1"')
        self.assertEqual(set(json.loads(call.kwargs['body'])), {'id', 'snippet'})
        for etag in (None, '', 'x\r\nInjected: value', '"unbalanced', '*'):
            with self.assertRaises(pub.PublicationError):
                pub.validate_request('update_snippet', 'FAKE', {**arguments, 'etag': etag})
        for extra in ({'status': {}}, {'snippet': {**arguments['snippet'], 'unapproved': 'secret'}}):
            with self.assertRaises(pub.PublicationError):
                pub.validate_request('update_snippet', 'FAKE', {**arguments, **extra})
        response.status = 412
        response.read.return_value = b'SECRET_PROVIDER_BODY'
        with self.assertRaises(pub.PublicationError) as error:
            pub.handle_request('update_snippet', 'FAKE', arguments, self.uploads, lambda: connection)
        self.assertNotIn('SECRET_PROVIDER_BODY', str(error.exception))

    def test_update_tools_dispatch_and_reject_unsupported_fields(self):
        self.update_fixture()
        plan = yt.tool_call(self.youtube, 'prepare_video_update', {'channel_id': CHANNEL, 'video_id': VIDEO, 'title': 'Tool title'})
        result = yt.tool_call(self.youtube, 'apply_video_update', {'channel_id': CHANNEL, 'plan_id': plan['plan_id'], 'confirmation_hash': plan['confirmation_hash']})
        self.assertEqual(result['receipt']['title'], 'Tool title')
        with self.assertRaises(yt.SafeError):
            yt.tool_call(self.youtube, 'prepare_video_update', {'channel_id': CHANNEL, 'video_id': VIDEO, 'title': 'Tool title', 'unsupported_field': 'public'})

    def test_update_etag_race_stops_without_overwriting(self):
        plan = self.update_fixture()
        remote = self.google.publication
        def concurrent_change(operation, token, arguments):
            if operation == 'update_snippet':
                self.google.etag = '"someone-else-wrote"'
            return remote(operation, token, arguments)
        with patch.object(self.google, 'publication', side_effect=concurrent_change):
            with self.assertRaisesRegex(pub.PublicationError, '412'):
                self.apply_update(plan)
        self.assertEqual(self.google.metadata['snippet']['title'], 'Original title')

    def test_update_readback_mismatch_does_not_claim_success_or_write_again(self):
        plan = self.update_fixture()
        remote = self.google.publication
        def altered_result(operation, token, arguments):
            result = remote(operation, token, arguments)
            if operation == 'update_snippet':
                self.google.metadata['snippet']['description'] = 'Unexpected remote description'
            return result
        with patch.object(self.google, 'publication', side_effect=altered_result):
            with self.assertRaisesRegex(pub.PublicationError, 'readback'):
                self.apply_update(plan)
        with self.assertRaises(pub.PublicationError):
            self.apply_update(plan)
        self.assertEqual([operation for operation, _ in self.google.operations].count('update_snippet'), 1)

    def test_update_server_added_audio_default_is_reported_only_after_a_write_attempt(self):
        self.update_fixture()
        self.google.metadata['snippet'].pop('defaultAudioLanguage')
        plan = self.publisher.prepare_update(CHANNEL, VIDEO, title='Default language test')
        self.google.metadata['snippet']['defaultAudioLanguage'] = 'en-US'
        with self.assertRaises(pub.PublicationError):
            self.apply_update(plan)
        self.assertNotIn('update_snippet', [operation for operation, _ in self.google.operations])
        self.google.metadata['snippet'].pop('defaultAudioLanguage')
        self.google.add_audio_default = True
        self.google.update_reply_lost = True
        with self.assertRaises(pub.PublicationError):
            self.apply_update(plan)
        self.google.update_reply_lost = False
        result = self.apply_update(plan)
        self.assertEqual(result['phase'], 'complete')
        self.assertEqual(result['receipt']['server_added_fields'], {'defaultAudioLanguage': 'en-US'})
        self.assertEqual([operation for operation, _ in self.google.operations].count('update_snippet'), 1)

    def test_update_existing_audio_language_is_still_protected(self):
        plan = self.update_fixture()
        remote = self.google.publication
        def altered_language(operation, token, arguments):
            result = remote(operation, token, arguments)
            if operation == 'update_snippet':
                self.google.metadata['snippet']['defaultAudioLanguage'] = 'fr'
            return result
        with patch.object(self.google, 'publication', side_effect=altered_language):
            with self.assertRaisesRegex(pub.PublicationError, 'readback'):
                self.apply_update(plan)

    def test_new_preview_can_reapply_an_edit_after_a_completed_restore(self):
        first = self.update_fixture()
        self.apply_update(first)
        restore = self.publisher.prepare_update(CHANNEL, VIDEO, title='Original title', description='Original description')
        self.apply_update(restore)
        again = self.publisher.prepare_update(CHANNEL, VIDEO, title='Updated title', description='Updated description')
        self.assertNotEqual(again['plan_id'], first['plan_id'])
        self.assertEqual(again['phase'], 'prepared')
        self.apply_update(again)
        self.assertEqual(self.google.metadata['snippet']['title'], 'Updated title')
        self.assertEqual([operation for operation, _ in self.google.operations].count('update_snippet'), 3)

    def test_update_waits_for_delayed_readback_without_repeating_the_write(self):
        plan = self.update_fixture()
        remote = self.google.publication
        old_snippet = copy.deepcopy(self.google.metadata['snippet'])
        reads = [0]
        def lagging_readback(operation, token, arguments):
            result = remote(operation, token, arguments)
            wrote = any(name == 'update_snippet' for name, _ in self.google.operations)
            if operation == 'video_status' and wrote and reads[0] < 2:
                reads[0] += 1
                result['items'][0]['snippet'] = {**old_snippet, 'channelId': CHANNEL}
            return result
        with patch.object(self.google, 'publication', side_effect=lagging_readback):
            self.assertEqual(self.apply_update(plan)['phase'], 'complete')
        self.assertEqual([operation for operation, _ in self.google.operations].count('update_snippet'), 1)

    def test_update_pending_readback_resumes_with_reads_only(self):
        plan = self.update_fixture()
        remote = self.google.publication
        old_snippet = copy.deepcopy(self.google.metadata['snippet'])
        def stale_readback(operation, token, arguments):
            result = remote(operation, token, arguments)
            if operation == 'video_status':
                result['items'][0]['snippet'] = {**old_snippet, 'channelId': CHANNEL}
            return result
        with patch.object(self.google, 'publication', side_effect=stale_readback):
            self.assertEqual(self.apply_update(plan)['phase'], 'verifying')
            self.assertEqual(self.apply_update(plan)['phase'], 'verifying')
        self.assertEqual(self.apply_update(plan)['phase'], 'complete')
        self.assertEqual([operation for operation, _ in self.google.operations].count('update_snippet'), 1)

    def asset_fixture(self, kind='caption'):
        self.update_fixture()
        self.google.caption = 'existing'
        self.google.uploads = self.uploads
        args = {'thumbnail_file': 'cover.png'} if kind == 'thumbnail' else {'caption_id': 'EXISTING_TRACK', 'caption_file': 'english.srt'}
        return self.publisher.prepare_asset_update(CHANNEL, VIDEO, **args)

    def apply_asset(self, plan):
        return self.publisher.apply_asset_update(CHANNEL, plan['plan_id'], plan['confirmation_hash'])

    def test_asset_prepare_and_dispatch_do_not_write_media(self):
        plan = self.asset_fixture()
        self.assertEqual(plan['review']['preserved_caption']['language'], 'en')
        self.assertEqual(plan['review']['preserved_video']['status']['privacyStatus'], 'private')
        self.assertNotIn(str(self.root), json.dumps(plan))
        self.assertNotIn('FAKE_BEARER', json.dumps(plan))
        self.assertFalse({'thumbnail', 'caption_update'} & {op for op, _ in self.google.operations})
        youtube = Mock(publisher=self.publisher)
        result = yt.tool_call(youtube, 'get_video_captions', {'channel_id': CHANNEL, 'video_id': VIDEO})
        self.assertEqual(result['captions'][0]['id'], 'EXISTING_TRACK')
        prepared = yt.tool_call(youtube, 'prepare_video_asset_update', {'channel_id': CHANNEL, 'video_id': VIDEO, 'caption_id': 'EXISTING_TRACK', 'caption_file': 'english.srt'})
        self.assertEqual(yt.tool_call(youtube, 'apply_video_asset_update', {'channel_id': CHANNEL, 'plan_id': prepared['plan_id'], 'confirmation_hash': prepared['confirmation_hash']})['phase'], 'complete')

    def test_caption_replacement_preserves_track_id_settings_and_is_idempotent(self):
        plan = self.asset_fixture()
        before = pub.caption_snapshot(self.google.track)
        result = self.apply_asset(plan)
        self.assertEqual(result['phase'], 'complete')
        self.assertEqual(result['receipt']['caption_id'], 'EXISTING_TRACK')
        self.assertEqual(result['receipt']['cues_sha256'], pub.caption_digest(self.google.caption_text))
        self.assertEqual(pub.caption_snapshot(self.google.track), before)
        calls = len(self.google.operations)
        self.assertEqual(self.apply_asset(plan), result)
        self.assertEqual(len(self.google.operations), calls)
        self.assertEqual([o for o, _ in self.google.operations].count('caption_update'), 1)
        self.assertNotIn('caption', [o for o, _ in self.google.operations])

    def test_caption_srt_vtt_conversion_compares_cue_text_and_timing(self):
        first = '1\r\n00:00:00,000 --> 00:00:01,000\r\nText.\r\n'
        second = 'WEBVTT\n\n00:00.000 --> 00:01.000 align:start\nText.\n'
        self.assertEqual(pub.caption_digest(first), pub.caption_digest(second))
        self.assertNotEqual(pub.caption_digest(first), pub.caption_digest(second.replace('Text.', 'Other.')))
        self.assertNotEqual(pub.caption_digest(first), pub.caption_digest(second.replace('00:01.000', '00:01.001')))
        for invalid in ('Untimed', '1\n00:00:02,000 --> 00:00:01,000\nText', '1\n00:65:00,000 --> 00:66:00,000\nText'):
            with self.assertRaises(pub.PublicationError):
                pub.caption_digest(invalid)

    def test_asset_previews_require_one_exact_asset_and_safe_filename(self):
        self.update_fixture()
        for args in ({}, {'caption_id': 'EXISTING_TRACK'}, {'thumbnail_file': '../cover.png'},
                     {'thumbnail_file': 'cover.png', 'caption_id': 'EXISTING_TRACK', 'caption_file': 'english.srt'}):
            with self.assertRaises(pub.PublicationError):
                self.publisher.prepare_asset_update(CHANNEL, VIDEO, **args)

    def test_asset_channel_confirmation_and_scope_guards(self):
        plan = self.asset_fixture()
        for channel, binding in ((OTHER, plan['confirmation_hash']), (CHANNEL, '0' * 64)):
            with self.assertRaises(pub.PublicationError):
                self.publisher.apply_asset_update(channel, plan['plan_id'], binding)
        yt.private_write(self.private / (CHANNEL + '.json'), {'scopes': sorted(yt.SCOPES)})
        with self.assertRaises(pub.PublicationError):
            self.apply_asset(plan)
        self.assertNotIn('caption_update', [o for o, _ in self.google.operations])

    def test_caption_selection_rejects_other_video_and_automatic_tracks(self):
        self.asset_fixture()
        for key, value in (('videoId', 'x' * 11), ('trackKind', 'ASR')):
            previous = self.google.track['snippet'][key]
            self.google.track['snippet'][key] = value
            with self.assertRaises(pub.PublicationError):
                self.publisher.prepare_asset_update(CHANNEL, VIDEO, caption_id='EXISTING_TRACK', caption_file='english.srt')
            self.google.track['snippet'][key] = previous
        with self.assertRaises(pub.PublicationError):
            self.publisher.prepare_asset_update(CHANNEL, VIDEO, caption_id='MISSING_TRACK', caption_file='english.srt')

    def test_stale_caption_or_video_preview_prevents_writes(self):
        plan = self.asset_fixture()
        self.google.track['etag'] = '"concurrent"'
        with self.assertRaises(pub.PublicationError):
            self.apply_asset(plan)
        self.google.track['etag'] = '"caption-v1"'
        self.google.caption_text = self.google.caption_text.replace('Original', 'Concurrent')
        with self.assertRaises(pub.PublicationError):
            self.apply_asset(plan)
        self.google.final_status['privacyStatus'] = 'public'
        with self.assertRaises(pub.PublicationError):
            self.apply_asset(plan)
        self.assertNotIn('caption_update', [o for o, _ in self.google.operations])

    def test_changed_asset_rejected_before_write_and_can_be_reprepared(self):
        plan = self.asset_fixture('thumbnail')
        self.file('cover.png', b'\x89PNG\r\n\x1a\nCHANGED_IMAGE')
        with self.assertRaises(pub.PublicationError):
            self.apply_asset(plan)
        fresh = self.publisher.prepare_asset_update(CHANNEL, VIDEO, thumbnail_file='cover.png')
        self.assertEqual(self.apply_asset(fresh)['phase'], 'complete')

    def test_thumbnail_acceptance_and_lost_response_are_not_pixel_verification(self):
        plan = self.asset_fixture('thumbnail')
        result = self.apply_asset(plan)
        self.assertEqual(result['phase'], 'complete')
        self.assertIn('acceptance only', result['receipt']['verification'])
        self.assertEqual(self.apply_asset(plan), result)
        fresh = self.publisher.prepare_asset_update(CHANNEL, VIDEO, thumbnail_file='cover.png')
        self.assertNotEqual(fresh['plan_id'], plan['plan_id'])
        self.google.asset_reply_lost = True
        with self.assertRaises(pub.PublicationError):
            self.apply_asset(fresh)
        self.assertEqual(self.apply_asset(fresh)['phase'], 'uncertain')
        self.assertEqual(self.apply_asset(fresh)['phase'], 'uncertain')
        self.assertEqual([o for o, _ in self.google.operations].count('thumbnail'), 2)

    def test_thumbnail_waits_for_processing_and_detects_changed_thumbnail_metadata(self):
        plan = self.asset_fixture('thumbnail')
        self.google.processing = 'processing'
        with self.assertRaises(pub.PublicationError):
            self.apply_asset(plan)
        self.google.processing = 'succeeded'
        self.google.metadata['snippet']['thumbnails'] = {'default': {'url': 'https://example.invalid/changed'}}
        with self.assertRaises(pub.PublicationError):
            self.apply_asset(plan)
        self.assertNotIn('thumbnail', [o for o, _ in self.google.operations])

    def test_caption_lost_reply_recovers_by_downloading_without_another_put(self):
        plan = self.asset_fixture()
        self.google.asset_reply_lost = True
        with self.assertRaises(pub.PublicationError):
            self.apply_asset(plan)
        self.assertEqual(self.apply_asset(plan)['phase'], 'complete')
        self.assertEqual([o for o, _ in self.google.operations].count('caption_update'), 1)

    def test_caption_delayed_processing_retries_only_reads(self):
        plan = self.asset_fixture()
        remote = self.google.publication
        def delayed(operation, token, args):
            result = remote(operation, token, args)
            if operation == 'caption_update':
                self.google.track['snippet']['status'] = 'syncing'
            return result
        with patch.object(self.google, 'publication', side_effect=delayed):
            self.assertEqual(self.apply_asset(plan)['phase'], 'verifying')
        self.assertEqual(self.apply_asset(plan)['phase'], 'verifying')
        self.google.track['snippet']['status'] = 'serving'
        self.assertEqual(self.apply_asset(plan)['phase'], 'complete')
        self.assertEqual([o for o, _ in self.google.operations].count('caption_update'), 1)

    def test_caption_pending_contents_and_unexpected_readback_never_repeat_write(self):
        plan = self.asset_fixture()
        old_text = self.google.caption_text
        remote = self.google.publication
        def stale(operation, token, args):
            result = remote(operation, token, args)
            if operation == 'caption_update':
                self.google.caption_text = old_text
            return result
        with patch.object(self.google, 'publication', side_effect=stale):
            self.assertEqual(self.apply_asset(plan)['phase'], 'verifying')
        self.assertEqual(self.apply_asset(plan)['phase'], 'verifying')
        self.google.caption_text = old_text.replace('Original', 'Unexpected')
        with self.assertRaises(pub.PublicationError):
            self.apply_asset(plan)
        self.assertEqual([o for o, _ in self.google.operations].count('caption_update'), 1)

    def test_caption_processing_failure_or_changed_settings_is_reported(self):
        plan = self.asset_fixture()
        self.google.asset_reply_lost = True
        with self.assertRaises(pub.PublicationError):
            self.apply_asset(plan)
        self.google.track['snippet']['status'] = 'failed'
        with self.assertRaisesRegex(pub.PublicationError, 'processing failed'):
            self.apply_asset(plan)
        self.google.track['snippet']['status'] = 'serving'
        self.google.track['snippet']['isDraft'] = True
        with self.assertRaisesRegex(pub.PublicationError, 'settings differ'):
            self.apply_asset(plan)

    def test_caption_update_transport_is_conditional_id_only_put_and_download_is_vtt(self):
        value = pub.asset(self.uploads, 'english.srt', kind='caption')
        response = Mock(status=200)
        response.read.return_value = b'{"id":"EXISTING_TRACK"}'
        connection = Mock()
        connection.getresponse.return_value = response
        pub.handle_request('caption_update', 'FAKE', {'caption_id': 'EXISTING_TRACK', 'file': value, 'etag': 'caption-v1'}, self.uploads, lambda: connection)
        args, kwargs = connection.request.call_args
        self.assertEqual(args, ('PUT', '/upload/youtube/v3/captions?part=id&uploadType=multipart'))
        self.assertEqual(kwargs['headers']['If-Match'], '"caption-v1"')
        self.assertIn(b'{"id": "EXISTING_TRACK"}', kwargs['body'])
        self.assertNotIn(b'"snippet"', kwargs['body'])
        response.read.return_value = b'WEBVTT\n\n00:00.000 --> 00:01.000\nText.\n'
        result = pub.handle_request('caption_download', 'FAKE', {'caption_id': 'EXISTING_TRACK'}, self.uploads, lambda: connection)
        self.assertEqual(connection.request.call_args.args, ('GET', '/youtube/v3/captions/EXISTING_TRACK?tfmt=vtt'))
        self.assertIn('Text.', result['caption_text'])
        for operation, arguments in (('caption_download', {'caption_id': '../secrets'}),
                                     ('caption_update', {'caption_id': 'EXISTING_TRACK', 'file': value, 'etag': 'x\r\nInjected: yes'})):
            with self.assertRaises(pub.PublicationError):
                pub.validate_request(operation, 'FAKE', arguments)

    def test_caption_etag_race_rejects_put_and_cannot_resend(self):
        plan = self.asset_fixture()
        remote = self.google.publication
        def raced(operation, token, args):
            if operation == 'caption_update':
                self.google.track['etag'] = '"other-editor"'
            return remote(operation, token, args)
        with patch.object(self.google, 'publication', side_effect=raced):
            with self.assertRaisesRegex(pub.PublicationError, '412'):
                self.apply_asset(plan)
        self.assertEqual(self.apply_asset(plan)['phase'], 'verifying')
        self.assertEqual([o for o, _ in self.google.operations].count('caption_update'), 1)

    def test_fresh_preparation_refreshes_a_stale_unattempted_source_etag(self):
        plan = self.asset_fixture()
        self.google.track['etag'] = '"fresh"'
        fresh = self.publisher.prepare_asset_update(CHANNEL, VIDEO, caption_id='EXISTING_TRACK', caption_file='english.srt')
        self.assertEqual(fresh['plan_id'], plan['plan_id'])
        self.assertEqual(self.apply_asset(fresh)['phase'], 'complete')

    def test_video_ownership_is_required_for_asset_reads_and_writes(self):
        plan = self.asset_fixture('thumbnail')
        self.google.channel_id = OTHER
        with self.assertRaises(pub.PublicationError):
            self.publisher.video_captions(CHANNEL, VIDEO)
        with self.assertRaises(pub.PublicationError):
            self.apply_asset(plan)
        self.assertNotIn('thumbnail', [o for o, _ in self.google.operations])


    def test_preserved_local_upload_fix_accepts_only_one_trimmed_final_newline(self):
        self.assertTrue(pub.same_snippet_value('description', 'Line', 'Line\n'))
        self.assertFalse(pub.same_snippet_value('description', 'Line', 'Line\n\n'))
        self.assertFalse(pub.same_snippet_value('description', 'Other', 'Line\n'))
        self.assertFalse(pub.same_snippet_value('title', 'Line', 'Line\n'))
        self.manifest.update(description='Line\n', hashtags=[])
        plan = self.prepare()
        remote = self.google.publication
        def trimmed(operation, token, args):
            result = remote(operation, token, args)
            if operation == 'upload_start':
                self.google.metadata['snippet']['description'] = 'Line'
            return result
        with patch.object(self.google, 'publication', side_effect=trimmed):
            for _ in range(20):
                result = self.advance(plan)
                if result['phase'] == 'complete':
                    break
        self.assertEqual(result['phase'], 'complete')

    def test_tags_category_and_languages_edit_and_clear_after_publication(self):
        self.update_fixture()
        self.google.final_status['privacyStatus'] = 'public'
        plan = self.publisher.prepare_update(CHANNEL, VIDEO, tags=['New tag', 'Another'], category_id='22', language='en-US', audio_language='fr')
        self.assertEqual(plan['review']['parts'], ['snippet'])
        result = self.apply_update(plan)
        self.assertEqual(result['phase'], 'complete')
        self.assertEqual(result['receipt']['verified_metadata']['snippet']['tags'], ['New tag', 'Another'])
        self.assertEqual(result['receipt']['verified_status'], 'public')
        clear = self.publisher.prepare_update(CHANNEL, VIDEO, tags=[])
        self.assertEqual(self.apply_update(clear)['receipt']['verified_metadata']['snippet']['tags'], [])

    def test_extended_edits_include_only_changed_parts_and_preserve_unrequested_fields(self):
        self.update_fixture()
        self.google.metadata['recordingDetails'] = {'recordingDate': '2020-01-02T00:00:00Z'}
        plan = self.publisher.prepare_update(CHANNEL, VIDEO, tags=['Reviewed tag'], privacy='unlisted', license='creativeCommon',
            embeddable=True, public_stats_viewable=True, made_for_kids=True, paid_promotion=True,
            language='en-US', audio_language='fr', recording_date='2025-02-03T05:30:00+05:30',
            localizations={'fr': {'title': 'Titre', 'description': 'Description'}})
        result = self.apply_update(plan)
        self.assertEqual(result['phase'], 'complete')
        self.assertEqual(result['receipt']['verified_status'], 'unlisted')
        self.assertEqual(self.google.metadata['snippet']['title'], 'Original title')
        self.assertEqual(self.google.metadata['snippet']['description'], 'Original description')
        self.assertEqual(self.google.metadata['recordingDetails']['recordingDate'], '2025-02-03T00:00:00Z')
        operation = [args for name, args in self.google.operations if name == 'update_metadata'][0]
        self.assertEqual(set(operation['metadata']), {'snippet', 'status', 'paidProductPlacementDetails', 'recordingDetails', 'localizations'})
        self.assertFalse(self.google.final_status['containsSyntheticMedia'])

    def test_status_only_edit_does_not_send_a_snippet_or_reset_settings(self):
        self.update_fixture()
        original = copy.deepcopy(self.google.metadata['snippet'])
        plan = self.publisher.prepare_update(CHANNEL, VIDEO, embeddable=True)
        self.assertEqual(plan['review']['parts'], ['status'])
        self.apply_update(plan)
        operation = [args for name, args in self.google.operations if name == 'update_metadata'][0]
        self.assertEqual(set(operation['metadata']), {'status'})
        self.assertEqual(operation['metadata']['status']['privacyStatus'], 'private')
        self.assertEqual(operation['metadata']['status']['license'], 'youtube')
        self.assertFalse(operation['metadata']['status']['publicStatsViewable'])
        self.assertNotIn('containsSyntheticMedia', operation['metadata']['status'])
        self.assertEqual(self.google.metadata['snippet'], original)

    def test_tags_reject_values_that_google_silently_drops_or_exceeds_limits(self):
        self.update_fixture()
        for tags in (['x'], ['tag', 'TAG'], ['a' * 101], ['  '], [1], ['ab' * 50] * 6, 'not an array'):
            with self.subTest(tags=tags):
                with self.assertRaises(pub.PublicationError):
                    self.publisher.prepare_update(CHANNEL, VIDEO, tags=tags)
        self.assertNotIn('update_snippet', [name for name, _ in self.google.operations])

    def test_new_schema_validates_boolean_array_and_object_arguments(self):
        self.update_fixture()
        for fields in ({'embeddable': 1}, {'made_for_kids': 'false'}, {'tags': 'tag'}, {'tags': [False]},
                       {'localizations': []}, {'category_id': 22}, {'language': ''}, {'recording_date': None}):
            with self.subTest(fields=fields):
                with self.assertRaises(yt.SafeError):
                    yt.tool_call(self.youtube, 'prepare_video_update', {'channel_id': CHANNEL, 'video_id': VIDEO, **fields})
        plan = yt.tool_call(self.youtube, 'prepare_video_update', {'channel_id': CHANNEL, 'video_id': VIDEO, 'embeddable': True, 'tags': []})
        self.assertEqual(self.apply_update(plan)['phase'], 'complete')

    def test_nested_localizations_and_metadata_values_are_checked_before_writes(self):
        self.update_fixture()
        for fields in ({'localizations': {'fr': {'title': 'Titre'}}}, {'localizations': {'invalid!': {'title': 'Titre', 'description': ''}}},
                       {'localizations': {'fr': {'title': '<bad>', 'description': ''}}}, {'paid_promotion': 1},
                       {'embeddable': 1}, {'privacy': 'members'}, {'license': 'invalid'}, {'recording_date': ''}, {'audio_language': ''}):
            with self.subTest(fields=fields):
                with self.assertRaises(pub.PublicationError):
                    self.publisher.prepare_update(CHANNEL, VIDEO, **fields)

    def test_localizations_can_be_cleared_without_touching_other_parts(self):
        self.update_fixture()
        self.google.metadata['localizations'] = {'fr': {'title': 'Titre', 'description': 'Ancien'}}
        plan = self.publisher.prepare_update(CHANNEL, VIDEO, localizations={})
        self.assertEqual(plan['review']['parts'], ['localizations'])
        self.assertEqual(self.apply_update(plan)['receipt']['verified_metadata']['localizations'], {})

    def test_scheduler_requires_future_time_zone_private_and_explicit_cancellation(self):
        self.update_fixture()
        future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        for fields in ({'publish_at': '2020-01-01T00:00:00Z'}, {'publish_at': '2030-01-01T00:00:00'},
                       {'publish_at': future, 'privacy': 'public'}):
            with self.assertRaises(pub.PublicationError):
                self.publisher.prepare_update(CHANNEL, VIDEO, **fields)
        self.google.final_status['privacyStatus'] = 'public'
        with self.assertRaises(pub.PublicationError):
            self.publisher.prepare_update(CHANNEL, VIDEO, publish_at=future, privacy='private')
        self.google.final_status['privacyStatus'] = 'private'
        plan = self.publisher.prepare_update(CHANNEL, VIDEO, publish_at=future)
        self.apply_update(plan)
        self.assertEqual(self.google.final_status['publishAt'], pub.timestamp(future))
        cancel = self.publisher.prepare_update(CHANNEL, VIDEO, publish_at='')
        self.assertEqual(self.apply_update(cancel)['phase'], 'complete')
        self.assertNotIn('publishAt', self.google.final_status)

    def test_expired_schedule_is_rejected_before_journaling_or_put(self):
        self.update_fixture()
        plan = self.publisher.prepare_update(CHANNEL, VIDEO, publish_at=(datetime.now(timezone.utc) + timedelta(days=1)).isoformat())
        original = pub.timestamp
        def reject_future(value, *, future=False):
            if future:
                raise pub.PublicationError('Schedule is no longer in the future')
            return original(value)
        with patch.object(pub, 'timestamp', side_effect=reject_future):
            with self.assertRaises(pub.PublicationError):
                self.apply_update(plan)
        self.assertEqual(self.publisher.read(self.publisher.update_paths(plan['plan_id'])[1])['phase'], 'prepared')
        self.assertNotIn('update_metadata', [name for name, _ in self.google.operations])

    def test_due_approved_schedule_can_verify_after_a_lost_reply_without_republishing(self):
        self.update_fixture()
        plan = self.publisher.prepare_update(CHANNEL, VIDEO, publish_at=(datetime.now(timezone.utc) + timedelta(days=1)).isoformat())
        self.google.update_reply_lost = True
        with self.assertRaises(pub.PublicationError):
            self.apply_update(plan)
        self.google.final_status.update(privacyStatus='public')
        self.google.final_status.pop('publishAt')
        actual_datetime = datetime
        with patch.object(pub, 'datetime') as clock:
            clock.fromisoformat.side_effect = actual_datetime.fromisoformat
            clock.now.return_value = actual_datetime.now(timezone.utc) + timedelta(days=2)
            self.assertEqual(self.apply_update(plan)['receipt']['verified_status'], 'public')
        self.assertEqual([name for name, _ in self.google.operations].count('update_metadata'), 1)

    def test_unrequested_extra_metadata_changes_make_previews_stale(self):
        self.update_fixture()
        plan = self.publisher.prepare_update(CHANNEL, VIDEO, tags=['Reviewed tag'])
        self.google.metadata['localizations'] = {'fr': {'title': 'Concurrent', 'description': ''}}
        with self.assertRaises(pub.PublicationError):
            self.apply_update(plan)
        self.assertNotIn('update_snippet', [name for name, _ in self.google.operations])

    def test_extended_metadata_lost_reply_and_repeat_are_read_only(self):
        self.update_fixture()
        plan = self.publisher.prepare_update(CHANNEL, VIDEO, embeddable=True, tags=['Reviewed tag'])
        self.google.update_reply_lost = True
        with self.assertRaises(pub.PublicationError):
            self.apply_update(plan)
        result = self.apply_update(plan)
        self.assertEqual(result['phase'], 'complete')
        calls = len(self.google.operations)
        self.assertEqual(self.apply_update(plan), result)
        self.assertEqual(len(self.google.operations), calls)
        self.assertEqual([name for name, _ in self.google.operations].count('update_metadata'), 1)

    def test_extended_etag_race_rejects_write_and_will_not_resend(self):
        self.update_fixture()
        plan = self.publisher.prepare_update(CHANNEL, VIDEO, embeddable=True)
        remote = self.google.publication
        def raced(operation, token, args):
            if operation == 'update_metadata':
                self.google.etag = '"concurrent"'
            return remote(operation, token, args)
        with patch.object(self.google, 'publication', side_effect=raced):
            with self.assertRaisesRegex(pub.PublicationError, '412'):
                self.apply_update(plan)
        self.assertEqual(self.apply_update(plan)['phase'], 'verifying')
        self.assertEqual([name for name, _ in self.google.operations].count('update_metadata'), 1)

    def test_write_only_synthetic_disclosure_requires_a_durable_exact_acknowledgment(self):
        self.update_fixture()
        plan = self.publisher.prepare_update(CHANNEL, VIDEO, synthetic_media=True)
        self.assertNotIn('containsSyntheticMedia', plan['review']['before']['status'])
        self.assertTrue(plan['review']['verification_limits'])
        result = self.apply_update(plan)
        self.assertEqual(result['receipt']['acknowledged_write_only_fields'], {'containsSyntheticMedia': True})
        self.assertNotIn('containsSyntheticMedia', result['receipt']['verified_metadata']['status'])
        self.assertEqual(self.apply_update(plan), result)
        missing_ack = self.publisher.prepare_update(CHANNEL, VIDEO, synthetic_media=False)
        self.google.update_reply_lost = True
        with self.assertRaises(pub.PublicationError):
            self.apply_update(missing_ack)
        self.assertEqual(self.apply_update(missing_ack)['phase'], 'uncertain')
        self.assertEqual(self.apply_update(missing_ack)['phase'], 'uncertain')
        self.assertEqual([name for name, _ in self.google.operations].count('update_metadata'), 2)

    def test_wrong_write_only_acknowledgment_does_not_claim_success(self):
        self.update_fixture()
        plan = self.publisher.prepare_update(CHANNEL, VIDEO, synthetic_media=True)
        remote = self.google.publication
        def wrong_ack(operation, token, args):
            result = remote(operation, token, args)
            if operation == 'update_metadata':
                result['status']['containsSyntheticMedia'] = False
            return result
        with patch.object(self.google, 'publication', side_effect=wrong_ack):
            self.assertEqual(self.apply_update(plan)['phase'], 'uncertain')
        self.assertEqual(self.apply_update(plan)['phase'], 'uncertain')

    def test_write_only_acknowledgment_survives_a_failed_followup_read(self):
        self.update_fixture()
        plan = self.publisher.prepare_update(CHANNEL, VIDEO, synthetic_media=False, embeddable=True)
        remote = self.google.publication
        def failed_read(operation, token, args):
            wrote = any(name == 'update_metadata' for name, _ in self.google.operations)
            if operation == 'video_status' and wrote:
                raise pub.PublicationError('Simulated read failure after a durable write acknowledgment')
            return remote(operation, token, args)
        with patch.object(self.google, 'publication', side_effect=failed_read):
            with self.assertRaises(pub.PublicationError):
                self.apply_update(plan)
        result = self.apply_update(plan)
        self.assertEqual(result['phase'], 'complete')
        self.assertEqual(result['receipt']['acknowledged_write_only_fields'], {'containsSyntheticMedia': False})
        self.assertEqual([name for name, _ in self.google.operations].count('update_metadata'), 1)

    def test_extended_transport_uses_exact_parts_conditional_put_and_rejects_unknown_parts(self):
        self.update_fixture()
        plan = self.publisher.prepare_update(CHANNEL, VIDEO, embeddable=True, tags=['Reviewed tag'])
        metadata = {part: plan['review']['after'][part] for part in plan['review']['parts']}
        response = Mock(status=200)
        response.read.return_value = b'{"id":"vvvvvvvvvvv"}'
        connection = Mock()
        connection.getresponse.return_value = response
        args = {'video_id': VIDEO, 'metadata': metadata, 'etag': '"version-1"'}
        pub.handle_request('update_metadata', 'FAKE', args, self.uploads, lambda: connection)
        request = connection.request.call_args
        self.assertEqual(request.args, ('PUT', '/youtube/v3/videos?part=snippet%2Cstatus'))
        self.assertEqual(request.kwargs['headers']['If-Match'], '"version-1"')
        self.assertEqual(set(json.loads(request.kwargs['body'])), {'id', 'snippet', 'status'})
        for invalid in ({'statistics': {}}, {'brandPartner': {}}, {'status': {'privacyStatus': 'private'}},
                        {'status': {**metadata['status'], 'uploadStatus': 'processed'}}):
            with self.assertRaises(pub.PublicationError):
                pub.validate_request('update_metadata', 'FAKE', {**args, 'metadata': invalid})

    def test_legacy_title_description_plans_still_resume(self):
        plan = self.update_fixture()
        old = copy.deepcopy(plan['review'])
        for key in ('format', 'parts', 'verification_limits'):
            old.pop(key)
        for label in ('before', 'after'):
            old[label] = {part: old[label][part] for part in ('snippet', 'status')}
            old[label]['status']['containsSyntheticMedia'] = False
        binding = pub.hashlib.sha256(json.dumps(old, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        plan_id = pub.hashlib.sha256(('video-update\n' + binding).encode()).hexdigest()
        paths = self.publisher.update_paths(plan_id)
        self.publisher.write(paths[0], {'review': old, 'confirmation_hash': binding})
        self.publisher.write(paths[1], {'phase': 'prepared'})
        result = self.publisher.apply_update(CHANNEL, plan_id, binding)
        self.assertEqual(result['phase'], 'complete')
        self.assertEqual(result['receipt']['title'], 'Updated title')

    def test_default_localization_readback_does_not_add_a_write_part_for_title_edits(self):
        self.update_fixture()
        self.google.echo_default_localization = True
        plan = self.publisher.prepare_update(CHANNEL, VIDEO, title='New main title')
        self.assertEqual(plan['review']['parts'], ['snippet'])
        self.assertEqual(self.apply_update(plan)['phase'], 'complete')
        self.assertNotIn('update_metadata', [name for name, _ in self.google.operations])

    def test_localizations_compare_translations_exactly_and_report_derived_default_alias(self):
        self.update_fixture()
        self.google.echo_default_localization = True
        translated = {'fr': {'title': 'Titre', 'description': 'Description'}}
        plan = self.publisher.prepare_update(CHANNEL, VIDEO, language='en-US', localizations=translated)
        result = self.apply_update(plan)
        self.assertEqual(result['phase'], 'complete')
        self.assertEqual(result['receipt']['server_added_localizations'], {'en-US': {'title': 'Original title', 'description': 'Original description'}})
        cleared = self.publisher.prepare_update(CHANNEL, VIDEO, localizations={})
        self.assertEqual(self.apply_update(cleared)['phase'], 'complete')
        self.assertEqual(self.google.metadata['localizations'], {})
        expected = plan['review']['after']
        wrong = copy.deepcopy(expected)
        wrong['localizations']['fr']['title'] = 'Unexpected translation'
        self.assertFalse(pub.same_metadata_snapshot(wrong, expected))

    def test_default_localization_cannot_override_main_text_without_approval(self):
        self.update_fixture()
        with self.assertRaises(pub.PublicationError):
            self.publisher.prepare_update(CHANNEL, VIDEO, localizations={'en': {'title': 'Unapproved main change', 'description': ''}})


    def test_title_test_error_is_sanitized_and_scoped_to_metadata_writes(self):
        self.update_fixture()
        arguments = {'video_id': VIDEO, 'etag': 'version-1', 'snippet': self.google.metadata['snippet']}
        for field, row in (('errors', {'reason': 'UPDATE_TITLE_NOT_ALLOWED_DURING_TEST_AND_COMPARE'}),
                           ('details', {'@type': 'type.googleapis.com/google.rpc.ErrorInfo',
                                        'reason': 'UPDATE_TITLE_NOT_ALLOWED_DURING_TEST_AND_COMPARE'})):
            response = Mock(status=400)
            response.read.return_value = json.dumps({'error': {'message': 'FAKE_SECRET https://evil.invalid', field: [row]}}).encode()
            connection = Mock()
            connection.getresponse.return_value = response
            with self.assertRaises(pub.VideoWriteBlocked) as caught:
                pub.handle_request('update_snippet', 'FAKE', arguments, self.uploads, lambda: connection)
            self.assertEqual(caught.exception.code, 'title_test_active')
            self.assertIn('title A/B test', str(caught.exception))
            self.assertEqual(caught.exception.result['studio_url'], 'https://studio.youtube.com/video/' + VIDEO + '/edit')
            self.assertNotIn('FAKE_SECRET', str(caught.exception))
            self.assertNotIn('evil.invalid', str(caught.exception))
            connection.request.assert_called_once()
            connection.close.assert_called_once()

    def test_thumbnail_forbidden_explains_ambiguity_without_claiming_an_active_test(self):
        value = pub.asset(self.uploads, 'cover.png', kind='thumbnail')
        response = Mock(status=403)
        response.read.return_value = b'{"error":{"message":"FAKE_SECRET","errors":[{"reason":"forbidden"}]}}'
        connection = Mock()
        connection.getresponse.return_value = response
        with self.assertRaises(pub.VideoWriteBlocked) as caught:
            pub.handle_request('thumbnail', 'FAKE', {'video_id': VIDEO, 'file': value}, self.uploads, lambda: connection)
        result = caught.exception.result
        self.assertEqual(result['reason_code'], 'thumbnail_forbidden')
        self.assertIn('one possible cause', result['message'])
        self.assertIn('channel access or video eligibility', result['message'])
        self.assertIn('Manage test', result['next'])
        self.assertNotIn('FAKE_SECRET', str(caught.exception))
        self.assertTrue(result['write_rejected'])
        self.assertFalse(result['retryable'])

    def test_unrelated_or_malformed_provider_errors_remain_generic(self):
        self.update_fixture()
        args = {'video_id': VIDEO, 'etag': 'version-1', 'snippet': self.google.metadata['snippet']}
        cases = [(403, b'{"error":{"errors":[{"reason":"forbidden"}]}}'),
                 (400, b'{"error":{"message":"UPDATE_TITLE_NOT_ALLOWED_DURING_TEST_AND_COMPARE FAKE_SECRET"}}'),
                 (400, b'{"error":{"errors":"UPDATE_TITLE_NOT_ALLOWED_DURING_TEST_AND_COMPARE"}}'),
                 (400, b'{"error":{"details":[{"reason":"UPDATE_TITLE_NOT_ALLOWED_DURING_TEST_AND_COMPARE"}]}}'),
                 (400, b'not JSON FAKE_SECRET'), (400, b'null'), (400, b'{"error":[]}'),
                 (400, b'FAKE_SECRET' * 7000),
                 (429, b'{"error":{"errors":[{"reason":"UPDATE_TITLE_NOT_ALLOWED_DURING_TEST_AND_COMPARE"}]}}')]
        for status, body in cases:
            with self.subTest(status=status, body_prefix=body[:30]):
                response = Mock(status=status)
                response.read.return_value = body
                connection = Mock()
                connection.getresponse.return_value = response
                with self.assertRaises(pub.PublicationError) as caught:
                    pub.handle_request('update_snippet', 'FAKE', args, self.uploads, lambda: connection)
                self.assertNotIsInstance(caught.exception, pub.VideoWriteBlocked)
                self.assertNotIn('FAKE_SECRET', str(caught.exception))
        body = b'{"error":{"errors":[{"reason":"forbidden"}]}}'
        for reason in ('quotaExceeded', 'insufficientPermissions'):
            self.assertIsNone(pub.video_error_code('thumbnail', {}, 403, body.replace(b'forbidden', reason.encode())))
        title = b'{"error":{"errors":[{"reason":"UPDATE_TITLE_NOT_ALLOWED_DURING_TEST_AND_COMPARE"}]}}'
        self.assertIsNone(pub.video_error_code('channel_description', {}, 400, title))
        self.assertIsNone(pub.video_error_code('update_metadata', {'metadata': {'status': {}}}, 400, title))

    def test_rejected_title_plans_keep_the_reason_without_retrying_or_refreshing(self):
        for combined in (False, True):
            with self.subTest(combined=combined):
                plan = self.update_fixture()
                if combined:
                    plan = self.publisher.prepare_update(CHANNEL, VIDEO, title='Other title', embeddable=True)
                before = copy.deepcopy((self.google.metadata, self.google.final_status))
                grant = (self.private / (CHANNEL + '.json')).read_bytes()
                remote = self.google.publication
                rejected = []
                def reject(operation, token, arguments):
                    if operation in ('update_snippet', 'update_metadata'):
                        rejected.append(operation)
                        raise pub.VideoWriteBlocked('title_test_active', VIDEO)
                    return remote(operation, token, arguments)
                with patch.object(self.google, 'publication', side_effect=reject):
                    result = self.apply_update(plan)
                    self.assertEqual(result['phase'], 'blocked')
                    self.assertNotIn('receipt', result)
                    self.assertEqual(result['reason_code'], 'title_test_active')
                    self.assertEqual(rejected, ['update_metadata' if combined else 'update_snippet'])
                restarted = pub.Publisher(self.youtube, self.private, self.uploads, yt.private_read, yt.private_write)
                with patch.object(self.youtube, 'access_token', side_effect=AssertionError('No token refresh on a blocked plan')), \
                     patch.object(self.google, 'publication', side_effect=AssertionError('No retry traffic')), \
                     patch.object(self.google, 'request', side_effect=AssertionError('No retry traffic')):
                    self.assertEqual(restarted.apply_update(CHANNEL, plan['plan_id'], plan['confirmation_hash']), result)
                self.assertEqual((self.google.metadata, self.google.final_status), before)
                self.assertEqual((self.private / (CHANNEL + '.json')).read_bytes(), grant)
                state = yt.private_read(self.publisher.update_paths(plan['plan_id'])[1])
                self.assertEqual(state, {'phase': 'blocked', 'reason_code': 'title_test_active'})
                fresh_args = {'title': 'Other title', 'embeddable': True} if combined else {'title': 'Updated title', 'description': 'Updated description'}
                fresh = self.publisher.prepare_update(CHANNEL, VIDEO, **fresh_args)
                self.assertNotEqual(fresh['plan_id'], plan['plan_id'])
                self.assertEqual(fresh['phase'], 'prepared')
                self.assertEqual(fresh['review'], plan['review'])
                self.assertEqual(self.apply_update(plan), result)
                self.assertEqual(rejected, ['update_metadata' if combined else 'update_snippet'])

    def test_rejected_thumbnail_plan_is_blocked_instead_of_uncertain_and_never_resends(self):
        plan = self.asset_fixture('thumbnail')
        before = copy.deepcopy((self.google.metadata, self.google.final_status))
        grant = (self.private / (CHANNEL + '.json')).read_bytes()
        remote = self.google.publication
        rejected = []
        def reject(operation, token, arguments):
            if operation == 'thumbnail':
                rejected.append(operation)
                raise pub.VideoWriteBlocked('thumbnail_forbidden', VIDEO)
            return remote(operation, token, arguments)
        with patch.object(self.google, 'publication', side_effect=reject):
            result = self.apply_asset(plan)
        self.assertEqual(result['phase'], 'blocked')
        self.assertNotIn('receipt', result)
        restarted = pub.Publisher(self.youtube, self.private, self.uploads, yt.private_read, yt.private_write)
        with patch.object(self.youtube, 'access_token', side_effect=AssertionError('No refresh')), \
             patch.object(self.google, 'publication', side_effect=AssertionError('No resend')):
            self.assertEqual(restarted.apply_asset_update(CHANNEL, plan['plan_id'], plan['confirmation_hash']), result)
        self.assertEqual(rejected, ['thumbnail'])
        self.assertEqual((self.google.metadata, self.google.final_status), before)
        self.assertFalse(self.google.thumbnail)
        self.assertEqual((self.private / (CHANNEL + '.json')).read_bytes(), grant)
        fresh = self.publisher.prepare_asset_update(CHANNEL, VIDEO, thumbnail_file='cover.png')
        self.assertNotEqual(fresh['plan_id'], plan['plan_id'])
        self.assertEqual(fresh['phase'], 'prepared')
        self.assertEqual(fresh['review'], plan['review'])
        self.assertEqual(self.apply_asset(plan), result)
        self.assertFalse(self.google.thumbnail)

    def test_mcp_marks_blocked_result_as_an_error_with_studio_guidance(self):
        self.update_fixture()
        result = {'plan_id': 'a' * 64, **pub.video_write_block('title_test_active', VIDEO)}
        request = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'apply_video_update', 'arguments': {}}}
        output = io.StringIO()
        with patch.object(yt.sys, 'stdin', io.StringIO(json.dumps(request) + '\n')), \
             patch.object(yt.sys, 'stdout', output), patch.object(yt, 'tool_call', return_value=result):
            yt.serve(self.youtube)
        response = json.loads(output.getvalue())['result']
        self.assertTrue(response['isError'])
        self.assertEqual(json.loads(response['content'][0]['text']), result)


if __name__ == '__main__':
    unittest.main(verbosity=2)
