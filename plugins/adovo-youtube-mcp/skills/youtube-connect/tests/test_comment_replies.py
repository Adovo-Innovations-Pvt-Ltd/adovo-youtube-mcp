"""Reply planning, once-only publication and broker checks with fake data only."""
from copy import deepcopy
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

CORE = Path(__file__).resolve().parents[1] / 'assets/connector'
spec = importlib.util.spec_from_file_location('reply_test_server', CORE / 'youtube_mcp.py')
yt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(yt)
pub = yt.PUB
CHANNEL = 'UC' + 'a' * 22
OTHER = 'UC' + 'b' * 22
VIDEO = 'v' * 11
THREAD = 'UgThread'
PARENT = 'UgParent'
DRAFT = 'Thanks for watching! <exact text> ✓\nSecond line.'


class FakeGoogle:
    def confirm_write(self, operation, token, args, channel_id, plan_id, confirmation_hash):
        self.approvals.append((operation, args['reply_text']))

    def __init__(self):
        self.approvals = []
        self.reads = []
        self.operations = []
        self.identity = {'id': CHANNEL, 'snippet': {'title': 'Fake channel'}}
        self.video = {'id': VIDEO, 'snippet': {'channelId': CHANNEL, 'title': 'Fake video', 'publishedAt': '2026-12-01'},
                      'contentDetails': {'duration': 'PT5S'}, 'status': {'privacyStatus': 'public'}}
        self.thread = {'id': THREAD, 'snippet': {'channelId': CHANNEL, 'videoId': VIDEO, 'canReply': True,
            'topLevelComment': {'id': PARENT, 'snippet': {'videoId': VIDEO, 'textDisplay': 'Original comment',
                'authorDisplayName': 'Fake viewer', 'authorChannelId': {'value': OTHER},
                'publishedAt': '2026-12-01', 'updatedAt': '2026-12-01', 'likeCount': 0}}}}
        self.reply = None
        self.lost_ack = False
        self.empty_ack = False
        self.fail_verify = False
        self.mutate_readback = None
        self.before_post = lambda: None

    def request(self, method, host, path, *, query, token):
        self.reads.append(path)
        assert method == 'GET' and host == yt.API_HOST and token == 'FAKE_ACCESS'
        return {'items': [deepcopy(self.identity if path.endswith('/channels') else
                                   self.video if path.endswith('/videos') else self.thread)]}

    def publication(self, operation, token, args):
        pub.validate_request(operation, token, args)
        self.operations.append(operation)
        if operation == 'comment_reply':
            self.before_post()
            self.reply = {'id': 'UgParent.NewReply', 'snippet': {'parentId': args['parent_comment_id'],
                'textOriginal': args['reply_text'], 'authorChannelId': {'value': CHANNEL}}}
            if self.lost_ack:
                raise pub.PublicationError('Simulated lost acknowledgment')
            return {} if self.empty_ack else deepcopy(self.reply)
        assert operation == 'comment_reply_status'
        if self.fail_verify:
            raise pub.PublicationError('Simulated readback failure')
        reply = deepcopy(self.reply)
        if self.mutate_readback:
            self.mutate_readback(reply)
        return {'items': [reply]}


class CommentReplyTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.private = Path(self.temporary.name)
        patcher = patch.object(yt, 'PRIVATE', self.private)
        patcher.start()
        self.addCleanup(patcher.stop)
        client = {'client_id': 'fake.apps.googleusercontent.com'}
        patcher = patch.object(yt, 'client_config', return_value=client)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.grant = yt.connection_path(CHANNEL)
        yt.private_write(self.grant, {'scopes': sorted(yt.PUBLISH_SCOPES), 'access_token': 'FAKE_ACCESS',
            'refresh_token': 'FAKE_REFRESH', 'expires_at': 9999999999,
            'client_fingerprint': yt.hashlib.sha256(client['client_id'].encode()).hexdigest()})
        self.before_grant = self.grant.read_bytes()
        self.google = FakeGoogle()
        self.youtube = yt.YouTube(self.google)
        self.publisher = self.youtube.publisher

    def prepare(self, draft=DRAFT):
        return yt.tool_call(self.youtube, 'prepare_comment_reply', {'channel_id': CHANNEL,
            'video_id': VIDEO, 'thread_id': THREAD, 'reply_text': draft})

    def publish(self, plan):
        return yt.tool_call(self.youtube, 'publish_comment_reply', {'channel_id': CHANNEL,
            'plan_id': plan['plan_id'], 'confirmation_hash': plan['confirmation_hash']})

    def test_preview_contains_exact_original_target_and_draft_but_never_posts(self):
        plan = self.prepare()
        target = plan['review']['target']
        self.assertEqual((target['channel_title'], target['video_title']), ('Fake channel', 'Fake video'))
        self.assertEqual(target['parent_comment']['comment_id'], PARENT)
        self.assertEqual(target['parent_comment']['text'], 'Original comment')
        self.assertEqual(plan['review']['reply_text'], DRAFT)
        self.assertEqual(plan['phase'], 'prepared')
        self.assertEqual(self.google.operations, [])
        self.assertEqual(self.grant.read_bytes(), self.before_grant)
        for path in self.private.glob('reply*.json'):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertNotIn('FAKE_ACCESS', json.dumps(plan))

    def test_decline_precedes_the_guard_and_attempt_journal(self):
        plan = self.prepare()
        with patch.object(self.google, 'confirm_write', side_effect=yt.SafeError('Declined')):
            with self.assertRaises(yt.SafeError):
                self.publish(plan)
        self.assertFalse(list(self.private.glob('replyguard-*')))
        self.assertFalse(self.google.operations)
        self.publish(plan)
        self.publish(plan)
        self.assertEqual(self.google.approvals, [('comment_reply', DRAFT)])

    def test_post_is_journaled_first_and_complete_plan_never_posts_twice(self):
        plan = self.prepare()
        def before_post():
            state = yt.private_read(self.publisher.reply_paths(plan['plan_id'])[1])
            self.assertEqual(state['phase'], 'attempted')
            self.assertEqual(len(list(self.private.glob('replyguard-*.json'))), 1)
        self.google.before_post = before_post
        complete = self.publish(plan)
        self.assertEqual(complete['phase'], 'complete')
        self.assertEqual(complete['receipt']['reply_text'], DRAFT)
        self.assertEqual(complete['receipt']['parent_comment_id'], PARENT)
        self.assertFalse(complete['receipt']['public_visibility_verified'])
        count = len(self.google.reads), len(self.google.operations)
        self.assertEqual(self.publish(plan), complete)
        self.assertEqual(self.prepare()['receipt'], complete['receipt'])
        self.assertEqual((len(self.google.reads), len(self.google.operations)), count)
        self.assertEqual(self.google.operations.count('comment_reply'), 1)
        self.assertEqual(self.grant.read_bytes(), self.before_grant)

    def test_wrong_hash_or_channel_stops_before_network(self):
        plan = self.prepare()
        before = len(self.google.reads)
        for changes in ({'confirmation_hash': '0' * 64}, {'channel_id': OTHER}):
            with self.assertRaises(pub.PublicationError):
                yt.tool_call(self.youtube, 'publish_comment_reply', {'channel_id': CHANNEL,
                    'plan_id': plan['plan_id'], 'confirmation_hash': plan['confirmation_hash'], **changes})
        self.assertEqual(len(self.google.reads), before)
        self.assertEqual(self.google.operations, [])

    def test_parent_edits_invalidate_old_approval_and_require_fresh_preview(self):
        plan = self.prepare()
        self.google.thread['snippet']['topLevelComment']['snippet']['textDisplay'] = 'Edited original'
        with self.assertRaisesRegex(pub.PublicationError, 'changed after preview'):
            self.publish(plan)
        updated = self.prepare()
        self.assertEqual(updated['plan_id'], plan['plan_id'])
        self.assertNotEqual(updated['confirmation_hash'], plan['confirmation_hash'])
        with self.assertRaises(pub.PublicationError):
            self.publish(plan)
        self.assertEqual(self.publish(updated)['phase'], 'complete')
        self.assertEqual(self.google.operations.count('comment_reply'), 1)

    def test_like_count_changes_do_not_invalidate_the_original_text(self):
        plan = self.prepare()
        self.google.thread['snippet']['topLevelComment']['snippet']['likeCount'] = 12
        self.assertEqual(self.publish(plan)['phase'], 'complete')

    def test_disabled_replies_or_held_parent_do_not_prepare_or_post(self):
        for changes in ({'canReply': False}, {'canReply': None}):
            self.google.thread['snippet'].update(changes)
            with self.assertRaisesRegex(pub.PublicationError, 'does not allow replies'):
                self.prepare()
        self.google.thread['snippet']['canReply'] = True
        self.google.thread['snippet']['topLevelComment']['snippet']['moderationStatus'] = 'heldForReview'
        with self.assertRaises(yt.SafeError):
            self.prepare()
        self.assertEqual(self.google.operations, [])

    def test_channel_video_thread_and_parent_boundaries_are_verified(self):
        for get, key, value in ((lambda: self.google.identity, 'id', OTHER),
                               (lambda: self.google.video['snippet'], 'channelId', OTHER),
                               (lambda: self.google.thread['snippet'], 'videoId', 'x' * 11),
                               (lambda: self.google.thread, 'id', 'WrongThread'),
                               (lambda: self.google.thread['snippet']['topLevelComment']['snippet'], 'parentId', 'AnotherParent')):
            obj = get()
            original = deepcopy(obj)
            obj[key] = value
            with self.subTest(field=key), self.assertRaises((pub.PublicationError, yt.SafeError)):
                self.prepare()
            obj.clear()
            obj.update(original)
        self.assertEqual(self.google.operations, [])

    def test_reply_text_validation_precedes_grant_or_api_access(self):
        for draft in ('', ' \n ', 'x' * 10001, 'bad\x00text', 'bad\rtext', '\ud800', None, True):
            with self.subTest(draft=repr(draft)), self.assertRaises((pub.PublicationError, yt.SafeError)):
                self.prepare(draft)
        self.assertEqual(self.google.reads, [])
        self.assertEqual(self.google.operations, [])

    def test_read_only_grants_never_trigger_consent_or_posting(self):
        entry = yt.private_read(self.grant)
        entry['scopes'] = sorted(yt.SCOPES)
        yt.private_write(self.grant, entry)
        before = self.grant.read_bytes()
        with self.assertRaisesRegex(yt.SafeError, 'View & Analytics'):
            self.prepare()
        self.assertEqual(self.grant.read_bytes(), before)
        self.assertEqual(self.google.reads, [])

    def test_lost_ack_never_resends_even_after_restart_or_new_draft(self):
        plan = self.prepare()
        other = self.prepare('Another draft')
        self.google.lost_ack = True
        self.assertEqual(self.publish(plan)['phase'], 'uncertain')
        self.publisher = yt.YouTube(self.google).publisher
        self.youtube.publisher = self.publisher
        count = len(self.google.reads), len(self.google.operations)
        self.assertEqual(self.publish(plan)['phase'], 'uncertain')
        self.assertEqual(self.prepare()['phase'], 'uncertain')
        with self.assertRaisesRegex(pub.PublicationError, 'unconfirmed'):
            self.prepare('New draft after uncertainty')
        with self.assertRaisesRegex(pub.PublicationError, 'unconfirmed'):
            self.publish(other)
        self.assertEqual((len(self.google.reads), len(self.google.operations)), count)
        self.assertEqual(self.google.operations.count('comment_reply'), 1)

    def test_missing_ack_id_is_uncertain_and_never_resends(self):
        plan = self.prepare()
        self.google.empty_ack = True
        self.assertEqual(self.publish(plan)['phase'], 'uncertain')
        self.assertEqual(self.publish(plan)['phase'], 'uncertain')
        self.assertEqual(self.google.operations.count('comment_reply'), 1)

    def test_known_reply_id_recovers_from_readback_failure_without_posting_again(self):
        plan = self.prepare()
        self.google.fail_verify = True
        self.assertEqual(self.publish(plan)['phase'], 'verifying')
        self.google.fail_verify = False
        self.assertEqual(self.publish(plan)['phase'], 'complete')
        self.assertEqual(self.google.operations.count('comment_reply'), 1)

    def test_reply_author_parent_id_and_exact_text_must_match_readback(self):
        plan = self.prepare()
        mutations = [lambda r: r['snippet'].update(parentId='WrongParent'),
                     lambda r: r['snippet'].update(authorChannelId={'value': OTHER}),
                     lambda r: r['snippet'].update(textOriginal='Changed text'),
                     lambda r: r.update(id='WrongReply')]
        for mutation in mutations:
            self.google.mutate_readback = mutation
            self.assertEqual(self.publish(plan)['phase'], 'verifying')
        self.google.mutate_readback = None
        self.assertEqual(self.publish(plan)['phase'], 'complete')
        self.assertEqual(self.google.operations.count('comment_reply'), 1)

    def test_moderation_is_reported_without_claiming_public_visibility(self):
        self.google.mutate_readback = lambda r: r['snippet'].update(moderationStatus='heldForReview')
        result = self.publish(self.prepare())
        self.assertEqual(result['receipt']['moderation_status'], 'heldForReview')
        self.assertFalse(result['receipt']['public_visibility_verified'])

    def test_state_journal_failure_prevents_the_post(self):
        plan = self.prepare()
        write = self.publisher.write
        def fail_state(path, value):
            if path == self.publisher.reply_paths(plan['plan_id'])[1]:
                raise OSError('Simulated state-write failure')
            return write(path, value)
        with patch.object(self.publisher, 'write', side_effect=fail_state), self.assertRaises(OSError):
            self.publish(plan)
        self.assertEqual(self.google.operations, [])

    def test_target_lock_rejects_concurrent_publish(self):
        plan = self.prepare()
        lock = self.publisher.reply_target(CHANNEL, VIDEO, THREAD)
        with self.publisher.locked(lock), self.assertRaisesRegex(pub.PublicationError, 'another process'):
            self.publish(plan)
        self.assertEqual(self.google.operations, [])

    def test_modified_local_plan_cannot_reuse_the_old_confirmation(self):
        plan = self.prepare()
        path = self.publisher.reply_paths(plan['plan_id'])[0]
        stored = yt.private_read(path)
        stored['review']['reply_text'] = 'Tampered'
        yt.private_write(path, stored)
        with self.assertRaisesRegex(pub.PublicationError, 'confirmation does not match'):
            self.publish(plan)
        self.assertEqual(self.google.operations, [])

    def broker_call(self, *, change=None, error=False):
        snapshot = pub.reply_snapshot(CHANNEL, VIDEO, THREAD, self.google.identity,
            {'video_id': VIDEO, 'title': self.google.video['snippet']['title']}, self.google.thread)
        args = {'channel_id': CHANNEL, 'video_id': VIDEO, 'thread_id': THREAD,
                'parent_comment_id': PARENT, 'reply_text': DRAFT, 'context_hash': pub.content_hash(snapshot)}
        if change:
            change(self.google)
        payloads = [{'items': [self.google.identity]}, {'items': [self.google.video]}, {'items': [self.google.thread]},
                    {'id': 'UgParent.Reply', 'snippet': {'parentId': PARENT, 'textOriginal': DRAFT}}]
        connections = []
        def connection():
            conn = Mock()
            response = Mock(status=403 if error and len(connections) == 3 else 200)
            payload = payloads[len(connections)]
            if response.status == 403:
                payload = {'error': {'message': 'FAKE_SECRET https://do-not-echo.invalid'}}
            response.read.return_value = json.dumps(payload).encode()
            conn.getresponse.return_value = response
            connections.append(conn)
            return conn
        try:
            result = pub.handle_request('comment_reply', 'FAKE_ACCESS', args, self.private, connection)
            return result, connections
        except pub.PublicationError:
            self.assertFalse(any(c.request.call_args.args[0] == 'POST' for c in connections) if change else False)
            raise

    def test_broker_only_posts_the_approved_parent_and_text_after_fixed_checks(self):
        result, connections = self.broker_call()
        calls = [c.request.call_args for c in connections]
        self.assertEqual([c.args[0] for c in calls], ['GET', 'GET', 'GET', 'POST'])
        self.assertEqual(calls[-1].args[1], '/youtube/v3/comments?part=snippet')
        self.assertEqual(json.loads(calls[-1].kwargs['body']), {'snippet': {'parentId': PARENT, 'textOriginal': DRAFT}})
        self.assertEqual(result['id'], 'UgParent.Reply')
        self.assertTrue(all(c.close.called for c in connections))

    def test_broker_stale_context_or_foreign_channel_never_posts(self):
        for change in (lambda g: g.thread['snippet']['topLevelComment']['snippet'].update(textDisplay='Changed'),
                       lambda g: g.identity.update(id=OTHER)):
            with self.assertRaises(pub.PublicationError):
                self.broker_call(change=change)
            self.google = FakeGoogle()

    def test_broker_rejects_extra_fields_bad_ids_and_invalid_text_before_network(self):
        base = {'channel_id': CHANNEL, 'video_id': VIDEO, 'thread_id': THREAD, 'parent_comment_id': PARENT,
                'reply_text': DRAFT, 'context_hash': 'a' * 64}
        for change in ({'url': 'https://bad.invalid'}, {'reply_text': ''}, {'parent_comment_id': 'https://bad.invalid'},
                       {'channel_id': OTHER + 'x'}, {'context_hash': 'bad'}):
            connection = Mock()
            with self.assertRaises(pub.PublicationError):
                pub.handle_request('comment_reply', 'FAKE_ACCESS', {**base, **change}, self.private, connection)
            connection.assert_not_called()
        for operation in ('comment_delete', 'comment_update', 'comment_moderate'):
            with self.assertRaises(pub.PublicationError):
                pub.validate_request(operation, 'FAKE', {})

    def test_broker_provider_error_body_is_never_exposed(self):
        with self.assertRaises(pub.PublicationError) as caught:
            self.broker_call(error=True)
        self.assertIn('HTTP 403', str(caught.exception))
        self.assertNotIn('FAKE_SECRET', str(caught.exception))
        self.assertNotIn('do-not-echo.invalid', str(caught.exception))

    def test_readback_route_is_one_fixed_get_with_no_video_id_assumption(self):
        connection = Mock()
        response = Mock(status=200)
        response.read.return_value = b'{"items":[]}'
        connection.getresponse.return_value = response
        result = pub.handle_request('comment_reply_status', 'FAKE_ACCESS', {'reply_id': 'UgParent.Reply'},
            self.private, lambda: connection)
        self.assertEqual(result, {'items': []})
        self.assertEqual(connection.request.call_args.args, ('GET', '/youtube/v3/comments?part=snippet&id=UgParent.Reply&textFormat=plainText'))


if __name__ == '__main__':
    unittest.main()
