"""End-to-end collection tests using local simulated YouTube resources and fake grants."""
from copy import deepcopy
from datetime import datetime, timezone, timedelta
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


CORE = Path(__file__).resolve().parents[1] / 'assets/connector'
spec = importlib.util.spec_from_file_location('yt', CORE / 'youtube_mcp.py')
yt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(yt)
col = yt.PUB.COL
CID, OTHER = 'UC' + 'a' * 22, 'UC' + 'b' * 22
ONE, TWO, BLOCKED = 'one1video01', 'two2video02', 'blacklist01'
PID = 'PLdemo'
BASE = '/youtube/v3/'


def review(keys, hours=0):
    return {'checked_at': (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat(),
            'video_ids': keys, 'studio_clear': True, 'desk_history_clear': True, 'copies_clear': True}


class Google:
    def confirm_write(self, operation, token, args, channel_id, plan_id, confirmation_hash):
        self.approvals.append(operation)

    def __init__(self):
        self.approvals = []
        self.owner = CID
        self.playlists, self.items, self.sections, self.writes = {}, {}, [], []
        self.videos = {v: {'id': v, 'snippet': {'channelId': CID, 'title': 'Demo ' + v},
                           'status': {'privacyStatus': 'public', 'uploadStatus': 'processed'}, 'contentDetails': {}}
                       for v in (ONE, TWO, BLOCKED)}
        self.drop = False

    def seed(self, pid=PID, keys=(ONE,), privacy='public'):
        self.playlists[pid] = {'id': pid, 'etag': 'old', 'snippet': {'title': 'A ' + pid, 'channelId': self.owner},
                               'status': {'privacyStatus': privacy}}
        self.items[pid] = [self.make_item(pid, key) for key in keys]

    def make_item(self, pid, key):
        return {'id': 'entry_' + key, 'etag': 'E1',
                'snippet': {'channelId': self.owner, 'playlistId': pid, 'title': 'Demo ' + key,
                            'resourceId': {'kind': 'youtube#video', 'videoId': key}}}

    def request(self, method, host, path, *, query, token):
        assert host == 'www.googleapis.com' and method == 'GET' and query['mine'] == 'true'
        return self.api(method, path, query=query)

    def publication(self, op, token, args):
        yt.PUB.validate_request(op, token, args)
        result = col.transfer(self.api, op, token, args)
        if self.drop and op in col.WRITE_OPS:
            self.drop = False
            raise OSError('simulated disconnect')
        return deepcopy(result)

    def api(self, method, path, *, query, data=None, headers=None):
        assert path.startswith(BASE)
        name = path[len(BASE):]
        if method == 'GET':
            if name == 'channels':
                rows = [{'id': self.owner, 'snippet': {'title': 'Test channel'}}]
            elif name == 'playlists':
                rows = [dict(v, contentDetails={'itemCount': len(self.items[k])}) for k, v in self.playlists.items()
                        if 'mine' in query or k in query['id'].split(',')]
            elif name == 'playlistItems':
                for entries in self.items.values():
                    for i, row in enumerate(entries):
                        row['snippet']['position'] = i
                if 'id' in query:
                    rows = [r for entries in self.items.values() for r in entries if r['id'] == query['id']]
                else:
                    rows = self.items[query['playlistId']]
            elif name == 'videos':
                rows = [self.videos[k] for k in query['id'].split(',') if k in self.videos]
            elif name == 'channelSections':
                rows = [r for r in self.sections if 'mine' in query or r['id'] == query['id']]
            else:
                raise AssertionError(path)
            offset = int(query.get('pageToken', '0'))
            end = offset + query.get('maxResults', 50)
            out = {'items': deepcopy(rows[offset:end])}
            if end < len(rows):
                out['nextPageToken'] = str(end)
            return out
        assert name in ('playlists', 'playlistItems', 'channelSections')
        if method in ('PUT', 'DELETE'):
            assert headers.get('If-Match')
        self.writes.append((method, name, deepcopy(data)))
        assert not any(k in json.dumps(data or {}) for k in ('studio_clear', 'rights_review', 'desk_history', 'register'))
        if name == 'playlists':
            if method == 'DELETE':
                assert set(query) == {'id'} and data is None and list(headers) == ['If-Match']
                key = query['id']
                assert headers['If-Match'] == '"' + self.playlists[key]['etag'] + '"'
                del self.playlists[key], self.items[key]
                return {'acknowledged': True}
            pid = data.get('id', 'PLnew')
            if method == 'POST':
                self.seed(pid, ())
            self.playlists[pid].update(deepcopy(data))
            self.playlists[pid]['snippet']['channelId'] = self.owner
            self.playlists[pid]['etag'] = 'updated'
            return {'id': pid}
        if name == 'playlistItems':
            if method == 'DELETE':
                for entries in self.items.values():
                    entries[:] = [r for r in entries if r['id'] != query['id']]
                return {}
            s = data['snippet']
            pid = s['playlistId']
            rows = self.items[pid]
            if method == 'PUT':
                rows[:] = [r for r in rows if r['id'] != data['id']]
            row = self.make_item(pid, s['resourceId']['videoId'])
            rows.insert(s.get('position', len(rows)), row)
            return row
        sid = query.get('id') or (data or {}).get('id', 'section01')
        self.sections[:] = [r for r in self.sections if r['id'] != sid]
        if method != 'DELETE':
            row = dict(deepcopy(data), id=sid, etag='etag1')
            row['snippet']['channelId'] = self.owner
            self.sections.insert(row['snippet']['position'], row)
        for n, row in enumerate(self.sections):
            row['snippet']['position'] = n
        return {'id': sid}


class Collections(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.reg = self.root / 'hold.md'
        self.reg.write_text('| YouTube ID | Title |\n| --- | --- |\n| ' + BLOCKED + ' | Never feature |\n')
        self.reg.chmod(0o600)
        self.current = self.root / 'claims.jsonl'
        self.current.write_text(json.dumps(dict(kind='claim', channel_id=OTHER, video_id=BLOCKED, title='Never feature')) + '\n')
        self.current.chmod(0o600)
        for obj, name, value in ((col, 'REGISTER_SUFFIX', str(self.reg)), (col, 'EXCLUSIONS_SUFFIX', str(self.current)),
                                 (yt, 'PRIVATE', self.root)):
            context = patch.object(obj, name, value)
            context.start()
            self.addCleanup(context.stop)
        self.g = Google()
        self.yt = yt.YouTube(self.g)
        self.yt.access_token = lambda cid: 'fake'
        self.grant = self.root / (CID + '.json')
        yt.private_write(self.grant, {'scopes': [col.SCOPE]})

    def call(self, name, **kwargs):
        return yt.tool_call(self.yt, name, {'channel_id': CID, **kwargs})

    def plan(self, action, **args):
        return self.call('prepare_playlist_update', action=action, **args)

    def apply(self, plan, **kwargs):
        fields = {k: plan[k] for k in ('channel_id', 'plan_id', 'confirmation_hash')}
        fields.update(approved=True)
        fields.update(kwargs)
        return self.call('apply_playlist_update' if plan['kind'] == 'playlist' else 'apply_home_layout', **fields)

    def test_private_by_default_approval_and_replay(self):
        p = self.plan('create', title='New list')
        self.assertEqual(p['after']['metadata']['privacy'], 'private')
        for change in ({'channel_id': OTHER}, {'confirmation_hash': '0'*64}, {'approved': False}):
            with self.assertRaises((yt.SafeError, col.CollectionError)):
                self.apply(p, **change)
        self.assertFalse(self.g.writes)
        result = self.apply(p)
        self.assertEqual(result['result']['playlist_id'], 'PLnew')
        self.assertEqual(result, self.apply(p))
        self.assertEqual(len(self.g.writes), 1)
        self.assertTrue(all((x.stat().st_mode & 0o077) == 0 for x in self.root.glob('collection*')))

    def test_create_ordered_populate_first(self):
        inputs = dict(title='New', description='See this.', privacy='public', video_ids=[TWO, ONE])
        preview = self.plan('create', **inputs)
        self.assertEqual(preview['phase'], 'review_required')
        self.assertNotIn('plan_id', preview)
        p = self.plan('create', **inputs, rights_review=review([TWO, ONE]))
        self.assertFalse(self.g.writes)
        for step in range(4):
            receipt = self.apply(p)
            self.assertEqual(receipt['phase'], 'more' if step < 3 else 'verified')
            self.assertEqual(self.g.playlists['PLnew']['status']['privacyStatus'], 'private' if step < 3 else 'public')
        self.assertEqual(receipt['result']['video_ids'], [TWO, ONE])
        self.assertEqual(len(self.g.writes), 4)

    def test_readonly_list_and_wrong_account(self):
        self.g.seed()
        self.g.seed('PLtwo')
        yt.private_write(self.grant, {'scopes': ['https://www.googleapis.com/auth/youtube.readonly']})
        self.assertEqual(self.call('list_playlists', max_results=1)['next_page_token'], '1')
        self.assertEqual(self.call('list_playlist_items', playlist_id=PID)['items'][0]['video_id'], ONE)
        with self.assertRaises(col.CollectionError):
            self.plan('create', title='No')
        self.g.owner = OTHER
        with self.assertRaises(col.CollectionError):
            self.call('list_home_sections')
        self.assertFalse(self.g.writes)

    def test_review_expiry_uncertainty_copy_and_register(self):
        for r in (review([TWO]), review([ONE], 25), review([ONE], -1), dict(review([ONE]), studio_clear=False),
                  dict(review([ONE]), desk_history_clear=1), dict(review([ONE]), copies_clear=False)):
            with self.assertRaises(col.CollectionError):
                self.plan('create', title='X', video_ids=[ONE], rights_review=r)
        for key in (BLOCKED, ONE):
            self.g.videos[ONE]['snippet']['title'] = 'NEVER feature!'
            with self.assertRaises(col.CollectionError):
                self.plan('create', title='X', video_ids=[key], rights_review=review([key]))
        self.g.videos[ONE]['snippet']['title'] = 'OK'
        self.reg.chmod(0o644)
        with self.assertRaises(col.CollectionError):
            self.plan('create', title='X', video_ids=[ONE])
        self.reg.unlink()
        with self.assertRaises(col.CollectionError):
            self.plan('create', title='X', video_ids=[ONE])
        self.assertFalse(self.g.writes)

    def test_register_change_blocks_public_step(self):
        p = self.plan('create', title='Y', privacy='public', video_ids=[ONE], rights_review=review([ONE]))
        self.apply(p)
        self.apply(p)
        self.reg.write_text(self.reg.read_text() + '| ' + ONE + ' | new claim |\n')
        with self.assertRaises(col.CollectionError):
            self.apply(p)
        self.assertEqual(self.g.playlists['PLnew']['status']['privacyStatus'], 'private')

    def test_ineligible_members_and_duplicates(self):
        self.g.seed()
        for fields in ({'privacyStatus': 'private'}, {'privacyStatus': 'unlisted'}, {'publishAt': 'later'}, {'uploadStatus': 'uploaded'}):
            with patch.dict(self.g.videos[TWO]['status'], fields), self.assertRaises(col.CollectionError):
                self.plan('add', playlist_id=PID, video_ids=[TWO])
        self.g.videos[TWO]['snippet']['channelId'] = OTHER
        for key in (ONE, TWO):
            with self.assertRaises(col.CollectionError):
                self.plan('add', playlist_id=PID, video_ids=[key])
        self.assertFalse(self.g.writes)

    def test_lost_ack_never_reposts(self):
        self.g.seed()
        p = self.plan('add', playlist_id=PID, video_ids=[TWO], rights_review=review([ONE, TWO]))
        self.g.drop = True
        with self.assertRaises(OSError):
            self.apply(p)
        self.assertEqual(self.apply(p)['phase'], 'verified')
        self.assertEqual(len(self.g.writes), 1)

    def test_lost_create_blocks_fresh_attempt(self):
        self.g.drop = True
        p = self.plan('create', title='New')
        with self.assertRaises(OSError):
            self.apply(p)
        for q in (p, self.plan('create', title='New', description='Again')):
            with self.assertRaises(col.CollectionError):
                self.apply(q)
        self.assertEqual(len(self.g.writes), 1)

    def test_metadata_order_and_removal(self):
        self.g.seed()
        r = self.g.playlists[PID]
        r['snippet']['defaultLanguage'] = 'en'
        r['localizations'] = {'fr': {'title': 'Un', 'description': 'Deux'}}
        p = self.plan('edit', playlist_id=PID, title='Changed', rights_review=review([ONE]))
        self.apply(p)
        self.assertEqual(self.g.writes[-1][2]['localizations']['fr']['title'], 'Un')
        self.apply(self.plan('add', playlist_id=PID, video_ids=[TWO], position=0, rights_review=review([TWO, ONE])))
        self.apply(self.plan('move', playlist_id=PID, item_id='entry_' + ONE, position=0, rights_review=review([ONE, TWO])))
        r = self.apply(self.plan('remove', playlist_id=PID, item_id='entry_' + ONE))
        self.assertEqual(r['result']['video_ids'], [TWO])
        self.assertIn(ONE, self.g.videos)

    def test_home_insert_move_delete_preserve_other_rows(self):
        self.g.seed()
        self.g.sections = [{'id': 'native', 'etag': 'e', 'snippet': {'channelId': CID, 'type': 'recentUploads', 'position': 0}}]
        fn = 'prepare_home_layout'
        p = self.call(fn, action='insert', playlist_ids=[PID], position=0, rights_review=review([ONE]))
        self.assertEqual(self.apply(p)['result'][0]['section_id'], 'section01')
        self.assertNotIn('title', self.g.writes[0][2]['snippet'])
        p = self.call(fn, action='update', section_id='section01', position=1, rights_review=review([ONE]))
        self.assertEqual(self.apply(p)['result'][0]['section_id'], 'native')
        with self.assertRaises(col.CollectionError):
            self.call(fn, action='remove', section_id='native')
        self.apply(self.call(fn, action='remove', section_id='section01'))
        self.assertEqual([r['id'] for r in self.g.sections], ['native'])
        self.assertIn(PID, self.g.playlists)

    def test_home_multiple_and_stale_membership(self):
        self.g.seed()
        self.g.seed('PLsecond', (TWO,))
        p = self.call('prepare_home_layout', action='insert', playlist_ids=[PID, 'PLsecond'], title='Explore',
                      rights_review=review([ONE, TWO]))
        self.g.items[PID].append(self.g.make_item(PID, BLOCKED))
        with self.assertRaises(col.CollectionError):
            self.apply(p)
        self.assertFalse(self.g.writes)

    def test_home_private_foreign_or_claimed(self):
        for kind in ('private', 'foreign', 'claimed'):
            self.g.seed(privacy='private' if kind == 'private' else 'public', keys=[BLOCKED if kind == 'claimed' else ONE])
            if kind == 'foreign':
                self.g.playlists[PID]['snippet']['channelId'] = OTHER
            with self.assertRaises(col.CollectionError):
                self.call('prepare_home_layout', action='insert', playlist_ids=[PID])
        self.assertFalse(self.g.writes)

    def test_broker_rejects_extra_keys_or_other_owner(self):
        args = {'channel_id': CID, 'playlist_id': PID, 'video_id': ONE, 'position': None}
        for change in ({'url': 'invalid'}, {'position': True}, {'playlist_id': '../other'}, {'video_id': 'secret'}):
            with self.assertRaises(col.CollectionError):
                yt.PUB.validate_request('collection_add', 'fake', dict(args, **change))
        self.g.owner = OTHER
        with self.assertRaises(col.CollectionError):
            col.transfer(self.g.api, 'collection_add', 'fake', args)
        self.assertFalse(self.g.writes)


    def test_filename_or_original_source_id_survives_rename(self):
        self.reg.write_text(self.reg.read_text() + '\nOriginal 1234567890123456 renamed.mp4\n')
        for name in ('renamed.mp4', '1234567890123456-other-copy.mp4', 'Never feature.mov'):
            self.g.videos[ONE]['fileDetails'] = {'fileName': name}
            with self.assertRaises(col.CollectionError):
                self.plan('create', title='X', video_ids=[ONE], rights_review=review([ONE]))
        self.g.videos[ONE]['fileDetails'] = {'fileName': 'different-file.mov'}
        p = self.plan('create', title='X', video_ids=[ONE], rights_review=review([ONE]))
        self.assertNotIn('different-file', json.dumps(p))
        self.g.videos[ONE]['fileDetails'] = {'fileName': 'changed.mp4'}
        with self.assertRaises(col.CollectionError):
            self.apply(p)
        self.assertFalse(self.g.writes)

    def test_decline_allows_corrected_plan(self):
        p = self.plan('create', title='Example')
        with patch.object(self.g, 'publication', side_effect=col.Rejected('declined')), self.assertRaises(col.Rejected):
            self.apply(p)
        q = self.plan('create', title='Example', description='corrected')
        self.assertEqual(self.apply(q)['phase'], 'verified')

    def test_second_channel_independent_grant(self):
        self.g.owner = OTHER
        yt.private_write(self.root / (OTHER + '.json'), {'scopes': [col.SCOPE]})
        p = self.call('prepare_playlist_update', channel_id=OTHER, action='create', title='Other')
        self.assertEqual(self.apply(p)['channel_id'], OTHER)
        self.assertEqual(self.g.playlists['PLnew']['snippet']['channelId'], OTHER)

    def test_mutated_plan_and_changed_grant_refused(self):
        p = self.plan('create', title='New list')
        yt.private_write(self.grant, {'scopes': []})
        with self.assertRaises(col.CollectionError):
            self.apply(p)
        yt.private_write(self.grant, {'scopes': [col.SCOPE]})
        path = self.root / ('collection-plan-' + p['plan_id'] + '.json')
        data = yt.private_read(path)
        data['steps'][0][1]['metadata']['privacy'] = 'public'
        yt.private_write(path, data)
        with self.assertRaises(col.CollectionError):
            self.apply(p)
        self.assertFalse(self.g.writes)

    def test_actual_broker_accepts_only_scoped_delete_204(self):
        from unittest.mock import Mock
        con = Mock()
        answers = []
        def response(code, body):
            r = Mock(status=code)
            r.read.return_value = json.dumps(body).encode() if body else b''
            return r
        self.g.seed()
        args = {'channel_id': CID, 'playlist_id': PID, 'item_id': 'entry_' + ONE, 'etag': 'E1'}
        for resource in ({'id': CID}, self.g.playlists[PID], self.g.items[PID][0]):
            answers.append(response(200, {'items': [resource]}))
        con.getresponse.side_effect = answers + [response(204, None)]
        result = yt.PUB.handle_request('collection_remove', 'fake', args, self.root, lambda: con)
        self.assertEqual(result, {})
        self.assertEqual(con.request.call_args.args, ('DELETE', BASE + 'playlistItems?id=entry_' + ONE))
        con.getresponse.side_effect = answers + [response(412, None)]
        with self.assertRaises(col.Rejected):
            yt.PUB.handle_request('collection_remove', 'fake', args, self.root, lambda: con)


    def scheduled(self, video=ONE, days=2):
        stamp = (datetime.now(timezone.utc) + timedelta(days=days)).isoformat(timespec='seconds').replace('+00:00', 'Z')
        self.g.videos[video]['status'].update(privacyStatus='private', publishAt=stamp)
        return stamp

    def test_mixed_25_day_private_creation_no_video_writes(self):
        keys = ['series%05d' % n for n in range(1, 26)]
        stamps = {}
        for n, key in enumerate(keys):
            self.g.videos[key] = deepcopy(self.g.videos[ONE])
            self.g.videos[key].update(id=key)
            self.g.videos[key]['snippet']['title'] = 'Episode ' + str(n + 1)
            if n >= 16:
                stamps[key] = self.scheduled(key, n-15)
        before = deepcopy(self.g.videos)
        preview = self.plan('create', title='December', video_ids=keys)
        self.assertEqual(preview['phase'], 'review_required')
        self.assertEqual({v['video_id']: v['scheduled_publish_at'] for v in preview['videos']
                          if v.get('privacy') == 'private'}, stamps)
        self.assertNotIn('plan_id', preview)
        p = self.plan('create', title='December', video_ids=keys, rights_review=review(keys))
        self.assertEqual(p['write_count'], 26)
        self.assertFalse(self.g.writes)
        for i in range(26):
            result = self.apply(p)
            self.assertEqual(result['result']['metadata']['privacy'], 'private')
            self.assertEqual(result['result']['video_ids'], keys[:i])
            self.assertEqual(result['phase'], 'verified' if i == 25 else 'more')
        self.assertEqual(result['verified_schedules'], stamps)
        self.assertEqual(result, self.apply(p))
        self.assertEqual(len(self.g.writes), 26)
        self.assertEqual(self.g.writes[0], ('POST', 'playlists', {
            'snippet': {'title': 'December', 'description': ''}, 'status': {'privacyStatus': 'private'}}))
        for key, write in zip(keys, self.g.writes[1:]):
            self.assertEqual(write, ('POST', 'playlistItems', {'snippet': {'playlistId': 'PLnew',
                               'resourceId': {'kind': 'youtube#video', 'videoId': key}}}))
        self.assertEqual(self.g.videos, before)

    def test_insert_before_existing_scheduled_member_and_replay(self):
        self.g.seed(privacy='private')
        first = self.scheduled()
        second = self.scheduled(TWO, 3)
        p = self.plan('add', playlist_id=PID, video_ids=[TWO], position=0, rights_review=review([TWO, ONE]))
        self.g.drop = True
        with self.assertRaises(OSError):
            self.apply(p)
        receipt = self.apply(p)
        self.assertEqual(receipt['verified_schedules'], {ONE: first, TWO: second})
        self.assertEqual(receipt['result']['video_ids'], [TWO, ONE])
        self.assertEqual(receipt, self.apply(p))
        self.assertEqual(len(self.g.writes), 1)
        self.assertEqual(self.g.writes[0][2]['snippet']['position'], 0)
        self.assertNotIn('publishAt', json.dumps(self.g.writes))

    def test_scheduled_never_staged_for_public_unlisted_or_home(self):
        self.scheduled()
        for privacy in ('public', 'unlisted'):
            with self.assertRaises(col.CollectionError):
                self.plan('create', title='No', privacy=privacy, video_ids=[ONE], rights_review=review([ONE]))
            self.g.seed(keys=(), privacy=privacy)
            with self.assertRaises(col.CollectionError):
                self.plan('add', playlist_id=PID, video_ids=[ONE], rights_review=review([ONE]))
            self.g.seed(privacy='private')
            with self.assertRaises(col.CollectionError):
                self.plan('edit', playlist_id=PID, privacy=privacy, rights_review=review([ONE]))
        for privacy in ('private', 'public'):
            self.g.seed(privacy=privacy)
            with self.assertRaises(col.CollectionError):
                self.call('prepare_home_layout', action='insert', playlist_ids=[PID], rights_review=review([ONE]))
        self.assertFalse(self.g.writes)

    def test_private_drafts_unlisted_and_invalid_or_past_dates_held(self):
        self.g.seed(keys=(), privacy='private')
        future = self.scheduled()
        past = self.scheduled(days=-1)
        invalid = [None, '', past, '2099-01-01', '2099-01-01T00:00:00', '2099-00-15T05:08:00Z',
                   '2099-01-01T10:00:00+06:72', 123, False, 'tomorrow']
        for stamp in invalid:
            with self.subTest(stamp=stamp), self.assertRaises(col.CollectionError):
                self.g.videos[ONE]['status']['publishAt'] = stamp
                self.plan('add', playlist_id=PID, video_ids=[ONE])
        for privacy in ('public', 'unlisted', 'unknown'):
            self.g.videos[ONE]['status'].update(privacyStatus=privacy, publishAt=future)
            with self.assertRaises(col.CollectionError):
                self.plan('create', title='No', video_ids=[ONE])
        self.g.videos[ONE]['status'].update(privacyStatus='private')
        self.g.videos[ONE]['status'].pop('publishAt')
        with self.assertRaises(col.CollectionError):
            self.plan('create', title='Draft', video_ids=[ONE])
        self.assertFalse(self.g.writes)

    def test_scheduled_eligibility_requires_processed_owned_unrestricted_upload(self):
        self.scheduled()
        for section, fields in (('snippet', {'channelId': OTHER}), ('snippet', {'liveBroadcastContent': 'upcoming'}),
                                ('status', {'uploadStatus': 'uploaded'}), ('status', {'uploadStatus': 'failed'}),
                                ('status', {'rejectionReason': 'copyright'}), ('status', {'failureReason': 'codec'}),
                                ('contentDetails', {'regionRestriction': {'blocked': ['XX']}})):
            with self.subTest(fields=fields), patch.dict(self.g.videos[ONE][section], fields), self.assertRaises(col.CollectionError):
                self.plan('create', title='Test', video_ids=[ONE], rights_review=review([ONE]))
        self.assertFalse(self.g.writes)

    def test_no_user_schedule_or_private_override_fields(self):
        self.scheduled()
        for override in ('publishAt', 'scheduled_publish_at', 'expected_publish_at', 'allow_scheduled', 'force'):
            with self.assertRaises(yt.SafeError):
                self.plan('create', title='Test', video_ids=[ONE], **{override: '2099-01-01T00:00:00Z'})
        self.assertFalse(self.g.writes)

    def test_changed_schedule_requires_fresh_approval_even_when_still_future(self):
        self.g.seed(keys=(), privacy='private')
        self.scheduled()
        checks = review([ONE])
        p = self.plan('add', playlist_id=PID, video_ids=[ONE], rights_review=checks)
        self.scheduled(days=7)
        q = self.plan('add', playlist_id=PID, video_ids=[ONE], rights_review=checks)
        self.assertNotEqual(p['confirmation_hash'], q['confirmation_hash'])
        for fields in ({}, {'confirmation_hash': q['confirmation_hash']}, {'channel_id': OTHER}):
            with self.assertRaises(col.CollectionError):
                self.apply(p, **fields)
        with self.assertRaises((col.CollectionError, yt.SafeError)):
            self.apply(q, approved=False)
        self.assertFalse(self.g.writes)

    def test_scheduled_cancelled_or_published_during_batch_stops_remaining_writes(self):
        for privacy in ('private', 'public'):
            self.scheduled(TWO)
            p = self.plan('create', title='Test '+privacy, video_ids=[ONE, TWO], rights_review=review([ONE, TWO]))
            self.apply(p)
            self.apply(p)
            self.g.videos[TWO]['status'].pop('publishAt')
            self.g.videos[TWO]['status']['privacyStatus'] = privacy
            before = len(self.g.writes)
            with self.assertRaises(col.CollectionError):
                self.apply(p)
            self.assertEqual(len(self.g.writes), before)

    def test_broker_revalidates_target_and_schedule_immediately_before_insert(self):
        self.g.seed(keys=(), privacy='private')
        stamp = self.scheduled()
        args = dict(channel_id=CID, playlist_id=PID, video_id=ONE, position=None, expected_publish_at=stamp)
        for privacy in ('public', 'unlisted', None):
            with patch.dict(self.g.playlists[PID]['status'], privacyStatus=privacy), self.assertRaises(col.CollectionError):
                col.transfer(self.g.api, 'collection_add_private', 'fake', args)
        with patch.dict(self.g.playlists[PID]['snippet'], channelId=OTHER), self.assertRaises(col.CollectionError):
            col.transfer(self.g.api, 'collection_add_private', 'fake', args)
        for change in (dict(expected_publish_at=None), dict(expected_publish_at='bad'), dict(status={}), dict(url='no')):
            with self.assertRaises(col.CollectionError):
                col.transfer(self.g.api, 'collection_add_private', 'fake', dict(args, **change))
        self.scheduled(days=5)
        with self.assertRaises(col.CollectionError):
            col.transfer(self.g.api, 'collection_add_private', 'fake', args)
        del args['expected_publish_at']
        with self.assertRaises(col.CollectionError):
            col.transfer(self.g.api, 'collection_add', 'fake', args)
        self.assertFalse(self.g.writes)

    def test_playlist_visibility_changes_before_apply(self):
        self.g.seed(keys=(), privacy='private')
        self.scheduled()
        p = self.plan('add', playlist_id=PID, video_ids=[ONE], rights_review=review([ONE]))
        self.g.playlists[PID]['status']['privacyStatus'] = 'public'
        with self.assertRaises(col.CollectionError):
            self.apply(p)
        self.assertFalse(self.g.writes)

    def test_post_write_release_change_holds_readback_without_resending(self):
        self.g.seed(keys=(), privacy='private')
        self.scheduled()
        p = self.plan('add', playlist_id=PID, video_ids=[ONE], rights_review=review([ONE]))
        send = self.g.publication
        def drift(op, token, args):
            result = send(op, token, args)
            if op == 'collection_add_private':
                self.scheduled(days=9)
            return result
        with patch.object(self.g, 'publication', side_effect=drift):
            for _ in range(2):
                with self.assertRaisesRegex(col.CollectionError, 'during verification'):
                    self.apply(p)
        self.assertEqual(len(self.g.writes), 1)

    def test_scheduled_review_blocks_incomplete_stale_or_claimed(self):
        self.scheduled()
        self.scheduled(BLOCKED)
        for check in ('studio_clear', 'desk_history_clear', 'copies_clear'):
            with self.assertRaises(col.CollectionError):
                self.plan('create', title='Review', video_ids=[ONE], rights_review=dict(review([ONE]), **{check:False}))
        with self.assertRaises(col.CollectionError):
            self.plan('create', title='Review', video_ids=[ONE], rights_review=review([ONE], 25))
        with self.assertRaises(col.CollectionError):
            self.plan('create', title='Review', video_ids=[BLOCKED], rights_review=review([BLOCKED]))
        self.assertFalse(self.g.writes)

    def test_new_cross_channel_copy_or_hold_after_approval_blocks_add(self):
        self.scheduled()
        original = self.current.read_text()
        self.g.videos[ONE]['fileDetails'] = {'fileName':'clip-source-9876543210123-copy.mov'}
        p = self.plan('create', title='Private', video_ids=[ONE], rights_review=review([ONE]))
        case = dict(channel_id=OTHER, video_id=TWO, title='Older case', kind='claim')
        for fields in (dict(video_id=ONE), dict(kind='copy',clip_id='9876543210123'),
                       dict(filename='clip-source-9876543210123-copy.mov'),
                       dict(kind='historical_hold',video_id=None,title=self.g.videos[ONE]['snippet']['title'])):
            self.current.write_text(original + json.dumps(dict(case, **fields)) + '\n')
            with self.assertRaises(col.CollectionError):
                self.apply(p)
            with self.assertRaises(col.CollectionError):
                self.plan('create', title='Try again', video_ids=[ONE])
        self.current.write_text(original + json.dumps(case) + '\n')
        with self.assertRaisesRegex(col.CollectionError, 'Register changed'):
            self.apply(p)
        self.assertFalse(self.g.writes)

    def test_current_register_missing_unsafe_incomplete_or_corrupt(self):
        self.scheduled()
        self.current.chmod(0o644)
        with self.assertRaises(col.CollectionError):
            self.plan('create', title='Test', video_ids=[ONE])
        self.current.chmod(0o600)
        for invalid in ('','{}','not-json',json.dumps(dict(channel_id=CID, kind='claim', video_id=TWO, title='Other'))):
            self.current.write_text(invalid)
            with self.assertRaises(col.CollectionError):
                self.plan('create', title='Test', video_ids=[ONE])
        self.current.unlink()
        with self.assertRaises(col.CollectionError):
            self.plan('create', title='Test', video_ids=[ONE])
        self.assertFalse(self.g.writes)


    def test_private_readback_lag_only_retries_get(self):
        self.g.seed(keys=(), privacy='private')
        self.scheduled()
        p = self.plan('add', playlist_id=PID, video_ids=[ONE], rights_review=review([ONE]))
        api = self.g.api
        delays = ['count', 'old']
        def lag(method, path, **kw):
            response = api(method, path, **kw)
            if self.g.writes and delays:
                if path == BASE+'playlists':
                    response['items'][0]['contentDetails']['itemCount'] = 0
                if path == BASE+'playlistItems' and method == 'GET' and delays.pop(0)=='old':
                    response['items'] = []
            return response
        with patch.object(self.g, 'api', side_effect=lag), patch.object(col, 'sleep') as pause:
            self.assertEqual(self.apply(p)['phase'], 'verified')
            self.assertEqual(pause.call_count, 2)
        self.assertEqual(len(self.g.writes), 1)

    def test_slow_private_creation_holds_then_reads_without_second_write(self):
        self.scheduled()
        p = self.plan('create', title='Private list', video_ids=[ONE], rights_review=review([ONE]))
        with patch.object(col.Collections, 'get_playlist', side_effect=col.IncompleteRead('lag')), patch.object(col, 'sleep'):
            with self.assertRaises(col.IncompleteRead):
                self.apply(p)
        self.assertEqual(self.apply(p)['steps_verified'], 1)
        self.assertEqual(len(self.g.writes), 1)
        self.assertEqual(self.apply(p)['phase'], 'verified')
        self.assertEqual(len(self.g.writes), 2)

    def test_190_public_only_plan_cannot_cover_newly_scheduled_item(self):
        self.g.seed(keys=(), privacy='private')
        p = self.plan('add', playlist_id=PID, video_ids=[ONE], rights_review=review([ONE]))
        plan = yt.private_read(self.root / ('collection-plan-' + p['plan_id'] + '.json'))
        del plan['exclusions']
        plan['steps'][0][0] = 'collection_add'
        del plan['steps'][0][1]['expected_publish_at']
        p['plan_id'] = col.digest(plan)
        p['confirmation_hash'] = col.digest(['youtube-collections-v1',plan])
        yt.private_write(self.root / ('collection-plan-' + p['plan_id'] + '.json'), plan)
        public_status = deepcopy(self.g.videos[ONE]['status'])
        self.scheduled()
        with self.assertRaises(col.CollectionError):
            self.apply(p)
        self.assertFalse(self.g.writes)
        self.g.videos[ONE]['status'] = public_status
        self.assertEqual(self.apply(p)['phase'], 'verified')

    def delete_plan(self, pid=PID):
        return self.call('prepare_playlist_deletion', playlist_id=pid)

    def delete_args(self, p):
        return dict({k: p[k] for k in ('channel_id', 'playlist_id', 'plan_id', 'confirmation_hash',
                                       'confirmation')}, approved=True)

    def perform_delete(self, p, **changes):
        return self.call('apply_playlist_deletion', **{**self.delete_args(p), **changes})

    def deletion_status(self, p):
        return self.call('get_playlist_deletion_status', playlist_id=p['playlist_id'], plan_id=p['plan_id'])

    def test_delete_preview_only_never_prompts_or_changes_youtube(self):
        self.g.seed(keys=(ONE, TWO), privacy='private')
        t = self.scheduled(TWO)
        with patch.object(col, 'chat_consent') as confirm:
            p = self.delete_plan()
            self.assertEqual(p['phase'], 'awaiting_approval')
            self.assertIsNone(p['after'])
            self.assertEqual(p['destination'], 'https://www.googleapis.com/youtube/v3/playlists')
            self.assertEqual(p['before']['channel_id'], CID)
            self.assertEqual(p['before']['metadata']['privacy'], 'private')
            self.assertEqual(p['before']['item_count'], 2)
            self.assertEqual(p['before']['video_statuses'][TWO]['scheduled_publish_at'], t)
            self.assertEqual(self.deletion_status(p)['phase'], 'awaiting_approval')
            self.assertNotIn('fake', json.dumps(p))
            confirm.assert_not_called()
        self.assertFalse(self.g.writes)
        self.assertTrue(all(r.stat().st_mode & 0o077 == 0 for r in self.root.glob('delete-playlist-*')))

    def test_delete_only_exact_private_playlist_preserves_both_others_and_schedule(self):
        self.g.seed(keys=(TWO,), privacy='private')
        self.g.seed('PLpublic', (ONE,TWO))
        self.g.seed('PLprivate', (ONE,TWO), 'private')
        stamp = self.scheduled(TWO)
        videos = deepcopy(self.g.videos)
        p = self.delete_plan()
        others = {k: deepcopy(v) for k,v in self.g.items.items() if k != PID}
        with patch.object(col, 'chat_consent', return_value=True) as confirm:
            result = self.perform_delete(p)
            self.assertEqual(result['phase'], 'verified')
            self.assertEqual(self.perform_delete(p), result)
            self.assertEqual(self.deletion_status(p), result)
            confirm.assert_called_once_with(p['before'], p['expires_at'])
        self.assertEqual(self.g.videos, videos)
        self.assertEqual(self.g.items, others)
        self.assertEqual(result['verified_schedules'], {TWO: stamp})
        self.assertEqual(result['video_writes'], 0)
        self.assertEqual(self.g.writes, [('DELETE','playlists',None)])
        self.assertNotIn(PID, self.g.playlists)

    def test_delete_approval_schema_is_exact_and_distinct(self):
        self.g.seed()
        p = self.delete_plan()
        args = self.delete_args(p)
        for field in args:
            missing = {k:v for k,v in args.items() if k!=field}
            with self.assertRaises(yt.SafeError):
                yt.tool_call(self.yt, 'apply_playlist_deletion', missing)
        with patch.object(col, 'chat_consent') as prompt:
            for change in ({'channel_id':OTHER}, {'playlist_id':'PLother'}, {'confirmation':'DELETE PLother'},
                           {'approved':False}, {'approved':1}, {'confirmation_hash':'0'*64}, {'confirmation':'yes'},
                           {'plan_id':'0'*64}, {'video_ids':[ONE]}, {'publish_at':'tomorrow'}, {'force':True}):
                with self.assertRaises((yt.SafeError, col.CollectionError)):
                    self.perform_delete(p, **change)
            with self.assertRaises(yt.SafeError):
                self.plan('delete', playlist_id=PID)
            edit = self.plan('create', title='Another')
            with self.assertRaises(col.CollectionError):
                self.perform_delete(p, plan_id=edit['plan_id'], confirmation_hash=edit['confirmation_hash'])
            prompt.assert_not_called()
        self.assertFalse(self.g.writes)

    def test_delete_invalid_ownership_system_and_readonly(self):
        self.g.seed()
        for pid in ('UUuploads','LLlikes','WL','RDsystem',PID+',PLanother','PLdemo?x=2','../PLdemo','PL','PLmissing'):
            with self.assertRaises((yt.SafeError,col.CollectionError)):
                self.delete_plan(pid)
        self.g.playlists[PID]['snippet']['channelId'] = OTHER
        with self.assertRaises(col.CollectionError):
            self.delete_plan()
        self.g.owner = OTHER
        with self.assertRaises(col.CollectionError):
            self.delete_plan()
        self.g.owner = CID
        self.g.seed()
        yt.private_write(self.grant, {'scopes':[]})
        with self.assertRaises(col.CollectionError):
            self.delete_plan()
        self.assertFalse(self.g.writes)

    def test_delete_stale_grant_and_modified_stored_preview(self):
        self.g.seed()
        p = self.delete_plan()
        yt.private_write(self.grant, {'scopes':[col.SCOPE],'refresh_token':'different'})
        with self.assertRaises(col.CollectionError):
            self.perform_delete(p)
        p = self.delete_plan()
        path = self.root / ('delete-playlist-plan-'+p['plan_id']+'.json')
        plan = yt.private_read(path)
        plan['preview']['playlist_id'] = 'PLsecond'
        yt.private_write(path,plan)
        with self.assertRaises(col.CollectionError):
            self.perform_delete(p)
        self.assertFalse(self.g.writes)

    def test_delete_snapshot_change_before_approval_blocks_dispatch(self):
        self.g.seed(keys=(ONE,TWO))
        p = self.delete_plan()
        self.g.playlists[PID]['snippet']['title']='New name'
        with self.assertRaises(col.CollectionError):
            self.perform_delete(p)
        p = self.delete_plan()
        self.g.items[PID].reverse()
        with self.assertRaises(col.CollectionError):
            self.perform_delete(p)
        p = self.delete_plan()
        self.g.playlists[PID]['status']['privacyStatus']='unlisted'
        with self.assertRaises(col.CollectionError):
            self.perform_delete(p)
        p = self.delete_plan()
        self.g.playlists[PID]['etag']='current'
        with self.assertRaises(col.CollectionError):
            self.perform_delete(p)
        p = self.delete_plan()
        self.scheduled(TWO)
        with self.assertRaises(col.CollectionError):
            self.perform_delete(p)
        self.assertFalse(self.g.writes)

    def test_delete_expiry_before_and_during_confirmation(self):
        self.g.seed()
        p = self.delete_plan()
        with patch.object(col,'time',return_value=p['expires_at']):
            with self.assertRaises(col.CollectionError):
                self.perform_delete(p)
            self.assertEqual(self.deletion_status(p)['phase'],'expired')
        clock = [p['expires_at']-5]
        def delayed(_, expires_at):
            clock[0] += 6
            return True
        with patch.object(col,'time',side_effect=lambda:clock[0]), patch.object(col,'chat_consent',side_effect=delayed):
            with self.assertRaises(col.Rejected):
                self.perform_delete(p)
        self.assertFalse(self.g.writes)

    def test_delete_ordinary_confirmation_without_chat_acceptance_fails_closed(self):
        self.g.seed()
        for answer in (False, None, 1, OSError('no interactive session')):
            p = self.delete_plan()
            with patch.object(col,'chat_consent',side_effect=[answer]) as prompt:
                with self.assertRaises(col.Rejected):
                    self.perform_delete(p)
                self.assertEqual(self.perform_delete(p)['phase'],'rejected')
                self.assertEqual(self.deletion_status(p)['phase'],'rejected')
                prompt.assert_called_once()
        self.assertFalse(self.g.writes)

    def test_delete_confirmation_cannot_override_live_drift(self):
        self.g.seed(privacy='private')
        self.scheduled()
        p = self.delete_plan()
        def change_time(_, expires_at):
            self.scheduled(days=4)
            return True
        with patch.object(col, 'chat_consent',side_effect=change_time):
            with self.assertRaises(col.Rejected):
                self.perform_delete(p)
        p = self.delete_plan()
        def add_video(_, expires_at):
            self.g.items[PID].append(self.g.make_item(PID,TWO))
            return True
        with patch.object(col,'chat_consent',side_effect=add_video):
            with self.assertRaises(col.Rejected):
                self.perform_delete(p)
        self.assertFalse(self.g.writes)

    def test_delete_home_impact_shown_and_rechecked_without_home_write(self):
        self.g.seed()
        p = self.delete_plan()
        self.g.sections.append({'id':'s','etag':'tag','snippet':{'channelId':CID,'type':'singlePlaylist',
                                 'position':0},'contentDetails':{'playlists':[PID]}})
        with self.assertRaises(col.CollectionError):
            self.perform_delete(p)
        current = self.delete_plan()
        self.assertEqual(current['before']['home_references'][0]['section_id'],'s')
        with patch.object(col, 'chat_consent', return_value=True):
            self.assertEqual(self.perform_delete(current)['home_writes'],0)
        self.assertEqual(self.g.writes,[('DELETE','playlists',None)])

    def test_delete_empty_and_unavailable_video_preserve_hold_registers(self):
        self.g.seed(keys=())
        self.g.seed('PLsecond', (BLOCKED,TWO),'unlisted')
        del self.g.videos[TWO]
        original = self.reg.read_bytes(),self.current.read_bytes()
        with patch.object(col,'chat_consent',return_value=True):
            self.assertEqual(self.perform_delete(self.delete_plan())['phase'],'verified')
            receipt = self.perform_delete(self.delete_plan('PLsecond'))
            self.assertEqual(receipt['unavailable_video_ids'],[TWO])
        self.assertEqual(original,(self.reg.read_bytes(),self.current.read_bytes()))
        self.assertIn(BLOCKED,self.g.videos)
        self.assertEqual(self.g.writes,[('DELETE','playlists',None)]*2)

    def test_delete_multiple_pages_and_duplicate_video_ids(self):
        keys=['v'+str(n).zfill(10) for n in range(54)]
        self.g.seed(keys=keys+[keys[0]])
        self.g.items[PID][-1]['id']='another_entry'
        for k in keys:
            self.g.videos[k]=dict(deepcopy(self.g.videos[ONE]),id=k)
        p=self.delete_plan()
        self.assertEqual(len(p['before']['items']),55)
        with patch.object(col,'chat_consent',return_value=True):
            self.assertEqual(self.perform_delete(p)['checked_video_count'],54)

    def test_delete_unstable_pages_or_over_limit_never_approved(self):
        self.g.seed(keys=(ONE,ONE))
        with self.assertRaises(col.CollectionError):
            self.delete_plan()
        self.g.seed(keys=[ONE]*501)
        with self.assertRaises(col.CollectionError):
            self.delete_plan()
        self.g.seed()
        original = self.g.api
        def no_rows(*args,**kwargs):
            return {'items':[]} if args[1].endswith('playlistItems') else original(*args,**kwargs)
        with patch.object(self.g,'api',side_effect=no_rows), self.assertRaises(col.CollectionError):
            self.delete_plan()
        self.assertFalse(self.g.writes)

    def test_delete_lost_response_reads_only_and_blocks_new_attempt(self):
        self.g.seed()
        p = self.delete_plan()
        self.g.drop = True
        with patch.object(col,'chat_consent',return_value=True) as prompt:
            self.assertEqual(self.perform_delete(p)['phase'],'verification_pending')
            with self.assertRaises(col.CollectionError):
                self.delete_plan()
            report = self.deletion_status(p)
            self.assertEqual(report['phase'],'absent_after_unconfirmed_attempt')
            self.assertFalse(report['acknowledged'])
            self.assertEqual(self.perform_delete(p),report)
            prompt.assert_called_once()
        self.assertEqual(len(self.g.writes),1)

    def test_delete_timeout_or_missing_owned_inventory_cannot_claim_success(self):
        self.g.seed()
        p = self.delete_plan()
        api = self.g.api
        def stale(method,path,**kw):
            if method=='DELETE':
                raise TimeoutError
            return api(method,path,**kw)
        with patch.object(self.g,'api',side_effect=stale),patch.object(col,'chat_consent',return_value=True):
            self.assertEqual(self.perform_delete(p)['phase'],'verification_pending')
        with patch.object(col,'sleep'):
            self.assertEqual(self.perform_delete(p)['phase'],'verification_pending')
            with self.assertRaises(col.CollectionError):
                self.delete_plan()
        self.assertFalse(self.g.writes)

    def test_delete_changed_schedule_after_dispatch_never_causes_corrective_write(self):
        self.g.seed()
        stamp=self.scheduled()
        p=self.delete_plan()
        api=self.g.api
        def external_change(method,path,**kw):
            result=api(method,path,**kw)
            if method=='DELETE':
                self.scheduled(days=10)
            return result
        with patch.object(self.g,'api',side_effect=external_change),patch.object(col,'chat_consent',return_value=True):
            result=self.perform_delete(p)
            self.assertTrue(result['playlist_absent'])
            self.assertEqual(result['phase'],'verification_pending')
            self.assertEqual(self.perform_delete(p)['phase'],'verification_pending')
        self.g.videos[ONE]['status']['publishAt']=stamp
        self.assertEqual(self.deletion_status(p)['phase'],'verified')
        self.assertEqual(len(self.g.writes),1)

    def test_unattached_broker_never_accepts_tool_arguments_as_consent(self):
        self.g.seed()
        plan = self.delete_plan()
        self.assertEqual(plan['confirmation_mode'], 'in_chat')
        with patch.object(col, 'CHAT_FDS', None):
            with self.assertRaisesRegex(col.Rejected, 'In-chat confirmation is unavailable'):
                self.perform_delete(plan)
        self.assertEqual(self.deletion_status(plan)['phase'], 'rejected')
        self.assertFalse(self.g.writes)

    def test_pre_upgrade_preview_cannot_be_applied_but_status_survives(self):
        self.g.seed()
        p = self.delete_plan()
        original = self.root / ('delete-playlist-plan-' + p['plan_id'] + '.json')
        saved = json.loads(original.read_text())
        self.assertEqual(saved['preview']['confirmation_mode'], 'in_chat')
        for field in ('confirmation_version', 'confirmation_mode'):
            saved['preview'].pop(field)
            p['plan_id'] = col.digest(saved)
            p['confirmation_hash'] = col.digest(['permanent-playlist-deletion-v1', saved])
            self.yt.publisher.write(self.root / ('delete-playlist-plan-' + p['plan_id'] + '.json'), saved)
            with patch.object(col, 'chat_consent') as ask:
                with self.assertRaisesRegex(col.CollectionError, 'fresh in-chat'):
                    self.perform_delete(p)
                ask.assert_not_called()
            self.assertEqual(self.deletion_status(p)['playlist_id'], PID)
            self.assertFalse(self.g.writes)

    def test_deadline_never_extends_the_preview_and_late_owner_input_is_rejected(self):
        import os
        self.g.seed()
        snapshot = self.delete_plan()['before']
        for remaining, allowed in ((5, 5), (900, 90)):
            rd, question = os.pipe()
            answer, wr = os.pipe()
            try:
                with patch.object(col, 'CHAT_FDS', (question, answer)), \
                     patch.object(col, 'time', return_value=100), \
                     patch('time.monotonic', side_effect=[10, 11, 10 + allowed]), \
                     patch('select.select', return_value=([answer], [], [])), \
                     patch.object(col.secrets, 'token_hex', return_value='c'*48), \
                     patch.object(col.secrets, 'randbelow', return_value=123456):
                    os.write(wr, ('c'*48 + ' accept DELETE 223456\n').encode())
                    with self.assertRaisesRegex(col.CollectionError, 'expired'):
                        col.chat_consent(snapshot, 100 + remaining)
                    data = json.loads(os.read(rd, 4096))
                    self.assertEqual(data['deadline'], 10 + allowed)
                    self.assertEqual(data['phrase'], 'DELETE 223456')
                self.assertFalse(self.g.writes)
            finally:
                for fd in (rd, question, answer, wr):
                    os.close(fd)

    def test_chat_timeout_and_replayed_consent_do_not_write(self):
        import os
        self.g.seed()
        for event in ('timeout', 'replay', 'closed', 'legacy', 'practice', 'wrong_phrase'):
            plan = self.delete_plan()
            rd, question = os.pipe()
            answer, wr = os.pipe()
            try:
                if event == 'replay':
                    os.write(wr, ('a' * 48 + ' accept DELETE 100000\n').encode())
                if event == 'legacy':
                    os.write(wr, ('b' * 48 + ' accept\n').encode())
                if event == 'practice':
                    os.write(wr, ('b' * 48 + ' accept TEST 100000\n').encode())
                if event == 'wrong_phrase':
                    os.write(wr, ('b' * 48 + ' accept DELETE 100001\n').encode())
                if event == 'closed':
                    os.close(wr)
                    wr = None
                ready = [] if event == 'timeout' else [answer]
                with patch.object(col, 'CHAT_FDS', (question, answer)), \
                     patch('select.select', return_value=(ready, [], [])), \
                     patch.object(col.secrets, 'token_hex', return_value='b'*48), \
                     patch.object(col.secrets, 'randbelow', return_value=0):
                    with self.assertRaises(col.Rejected):
                        self.perform_delete(plan)
                self.assertEqual(self.deletion_status(plan)['phase'], 'rejected')
                self.assertFalse(self.g.writes)
            finally:
                for fd in (rd, question, answer, wr):
                    if fd is not None:
                        os.close(fd)

    def test_in_chat_approval_real_pipes_fake_provider(self):
        import os
        import select
        import threading
        from contextlib import redirect_stdout
        from io import StringIO
        adapter_spec = importlib.util.spec_from_file_location(
            'test_chat_proxy', CORE.parents[1] / 'scripts/settings_mcp.py')
        adapter = importlib.util.module_from_spec(adapter_spec)
        adapter_spec.loader.exec_module(adapter)
        self.g.seed(keys=(ONE, TWO), privacy='private')
        stamp = self.scheduled(TWO)
        self.g.playlists[PID]['snippet']['title'] = 'Test\n\u202e[link](https://unsafe.invalid)'
        videos = deepcopy(self.g.videos)
        for reply in ('decline', 'cancel', 'unchecked', 'forged', 'wrong_id', 'checkbox_only',
                      'test_phrase', 'empty_phrase', 'wrong_phrase', 'valid'):
            plan = self.delete_plan()
            req = {'jsonrpc': '2.0', 'method': 'tools/call', 'id': 32,
                   'params': {'name': 'apply_playlist_deletion', 'arguments': self.delete_args(plan)}}
            proxy = adapter.CoreProxy.__new__(adapter.CoreProxy)
            proxy.forms = proxy.modern = True
            proxy.questions, ask = os.pipe()
            proxy.challenges = adapter.HostInput(proxy.questions)
            receive, proxy.answers = os.pipe()
            read, write = os.pipe()
            proxy.host = adapter.HostInput(read)
            result = []
            def worker():
                try:
                    result.append(self.perform_delete(plan))
                except Exception as error:
                    result.append(error)
            output = StringIO()
            with patch.object(col, 'CHAT_FDS', (ask, receive)), redirect_stdout(output):
                thread = threading.Thread(target=worker, daemon=True)
                thread.start()
                try:
                    self.assertTrue(select.select([proxy.questions], [], [], 2)[0])
                    self.assertFalse(self.g.writes)
                    # Only this simulated host's response can travel on the dedicated pipe.
                    def send_form(data, flush):
                        self.assertTrue(flush)
                        form = json.loads(data)
                        if form['method'] == 'notifications/cancelled':
                            self.assertEqual(reply, 'wrong_id')
                            return
                        output.write(data)
                        response = {'action': 'accept', 'content': {'delete_playlist': True}}
                        prompt = form['params']['requestedSchema']['properties']['typed_phrase']
                        phrase = prompt['title'].removeprefix('Type ')
                        self.assertRegex(phrase, r'^DELETE [1-9][0-9]{5}$')
                        self.assertNotIn('default', prompt)
                        if reply != 'checkbox_only':
                            response['content']['typed_phrase'] = phrase
                        if reply in ('decline', 'cancel'):
                            response = {'action': reply}
                        elif reply == 'test_phrase':
                            response['content']['typed_phrase'] = phrase.replace('DELETE', 'TEST')
                        elif reply == 'empty_phrase':
                            response['content']['typed_phrase'] = ''
                        elif reply == 'wrong_phrase':
                            response['content']['typed_phrase'] = phrase + '0'
                        elif reply == 'unchecked':
                            response['content']['delete_playlist'] = False
                        elif reply == 'forged':
                            response['content'] = {'approved': True}
                        packet = {'jsonrpc': '2.0', 'id': 'stale' if reply == 'wrong_id' else form['id'],
                                  'result': response}
                        os.write(write, (json.dumps(packet) + '\n').encode())
                    with patch.object(adapter, 'print', create=True, side_effect=send_form):
                        proxy._consent(req)
                    thread.join(2)
                    self.assertFalse(thread.is_alive())
                finally:
                    for fd in (proxy.questions, ask, receive, proxy.answers, read, write):
                        os.close(fd)
                form = json.loads(output.getvalue())
                self.assertEqual(form['method'], 'elicitation/create')
                self.assertEqual(form['params']['mode'], 'form')
                message = form['params']['message']
                for key in (CID, PID, col.DELETE_URL, '1 scheduled', '2 entries', 'private'):
                    self.assertIn(key, message)
                for key in ('\u202e', 'https://unsafe', stamp, plan['plan_id'], plan['confirmation_hash']):
                    self.assertNotIn(key, message)
                self.assertFalse(form['params']['requestedSchema']['properties']['delete_playlist']['default'])
                phrase = form['params']['requestedSchema']['properties']['typed_phrase']['title'][5:]
                self.assertNotIn(phrase, json.dumps(plan))
                self.assertNotIn(phrase, json.dumps(self.deletion_status(plan)))
                if reply != 'valid':
                    self.assertIsInstance(result[0], col.Rejected)
                    self.assertEqual(self.deletion_status(plan)['phase'], 'rejected')
                    self.assertFalse(self.g.writes)
                else:
                    self.assertEqual(result[0]['phase'], 'verified')
                    self.assertEqual(result[0]['verified_schedules'], {TWO: stamp})
                    self.assertEqual(self.perform_delete(plan), result[0])
                    self.assertEqual(self.g.writes, [('DELETE', 'playlists', None)])
                    self.assertEqual(self.g.videos, videos)

    def test_delete_actual_transport_only_exact_conditional_empty_body_and_204(self):
        from unittest.mock import Mock
        from urllib.parse import parse_qsl,urlsplit
        self.g.seed(privacy='private')
        self.scheduled()
        p = self.delete_plan()
        args = dict(playlist_id=PID, channel_id=CID, etag='old', expires_at=p['expires_at'],
                    snapshot_hash=col.digest(p['before']), approved=True, confirmation=p['confirmation'])
        def run(status,body):
            calls=[]
            con=Mock()
            def http(method,target,*,body,headers):
                parsed=urlsplit(target)
                query=dict(parse_qsl(parsed.query))
                if method=='GET':
                    if 'maxResults' in query:
                        query['maxResults']=int(query['maxResults'])
                    payload=json.dumps(self.g.api(method,parsed.path,query=query)).encode()
                    response=Mock(status=200)
                    response.read.return_value=payload
                    con.getresponse.return_value=response
                else:
                    calls.append((method,target,body,headers))
            def recv():
                if calls:
                    answer=Mock(status=status)
                    answer.read.return_value=body
                    return answer
                return con.getresponse.return_value
            con.request.side_effect=http
            con.getresponse.side_effect=recv
            with patch.object(col,'chat_consent',return_value=True):
                try:
                    return yt.PUB.handle_request(col.DELETE_OP,'test',args,self.root,lambda:con)
                finally:
                    self.assertEqual(len(calls),1)
                    method,path,sent,headers=calls[0]
                    self.assertEqual((method,path,sent),('DELETE',BASE+'playlists?id='+PID,None))
                    self.assertEqual(headers['If-Match'],'"old"')
        self.assertEqual(run(204,b''),{'acknowledged':True})
        with self.assertRaises(col.Rejected):
            run(412,b'{}')
        for code,body in ((204,b'unexpected'), (200,b'{}'), (500,b'')):
            with self.assertRaises(yt.PUB.PublicationError):
                run(code,body)

    def test_delete_broker_independently_checks_ownership_digest_and_flags(self):
        self.g.seed()
        p=self.delete_plan()
        args=dict(playlist_id=PID, channel_id=CID, etag='old', expires_at=p['expires_at'],
                  snapshot_hash=col.digest(p['before']), approved=True, confirmation=p['confirmation'])
        with patch.object(col,'chat_consent') as prompt:
            for patch_args in ({'channel_id':OTHER},{'playlist_id':'PLother','confirmation':'DELETE PLother'},
                               {'snapshot_hash':'0'*64},{'etag':'stale'},{'etag':'old\nmalicious'},
                               {'approved':1},{'confirmation':'DELETE'},{'video_id':ONE},
                               {'expires_at':9999999999},{'url':'https://invalid.example'}):
                with self.assertRaises(col.CollectionError):
                    self.g.publication(col.DELETE_OP,'fake',{**args,**patch_args})
            prompt.assert_not_called()
        self.assertFalse(self.g.writes)

    def test_delete_status_rejects_wrong_target_and_cannot_initiate_write(self):
        self.g.seed()
        p=self.delete_plan()
        with self.assertRaises(col.CollectionError):
            self.call('get_playlist_deletion_status',playlist_id='PLother',plan_id=p['plan_id'])
        with self.assertRaises(yt.SafeError):
            self.call('get_playlist_deletion_status',playlist_id=PID,plan_id=p['plan_id'],approved=True)
        self.assertFalse(self.g.writes)

    def test_delete_confirmed_with_delayed_inventory_never_repeats(self):
        self.g.seed()
        plan = self.delete_plan()
        original = self.g.api
        def stale_list(method, path, **kwargs):
            if path == BASE+'playlists' and kwargs['query'].get('mine') == 'true':
                return {'items': [{'id': PID}]}
            return original(method, path, **kwargs)
        with patch.object(self.g, 'api', side_effect=stale_list), patch.object(col, 'sleep'), \
             patch.object(col, 'chat_consent', return_value=True):
            result = self.perform_delete(plan)
            self.assertTrue(result['acknowledged'])
            self.assertEqual(result['phase'], 'verification_pending')
            self.assertEqual(self.perform_delete(plan)['phase'], 'verification_pending')
        self.assertEqual(self.deletion_status(plan)['phase'], 'verified')
        self.assertEqual(len(self.g.writes), 1)

    def test_delete_recover_receipt_without_releasing_another_guard(self):
        self.g.seed()
        plan = self.delete_plan()
        with patch.object(col, 'chat_consent', return_value=True):
            r = self.perform_delete(plan)
        guard = self.root / ('collection-guard-'+col.digest([CID,PID])+'.json')
        for key in (plan['plan_id'], '0'*64):
            yt.private_write(guard, {'phase':'pending', 'plan_id':key})
            self.assertEqual(self.deletion_status(plan), r)
            self.assertEqual(yt.private_read(guard)['phase'], 'verified' if key==plan['plan_id'] else 'pending')
        self.assertEqual(len(self.g.writes), 1)

    def test_delete_second_channel_uses_only_selected_grant(self):
        yt.private_write(self.root / (OTHER+'.json'), {'scopes':[col.SCOPE]})
        self.g.owner = OTHER
        self.g.seed(keys=(), privacy='unlisted')
        plan = self.call('prepare_playlist_deletion', channel_id=OTHER, playlist_id=PID)
        with patch.object(col, 'chat_consent', return_value=True):
            result = self.perform_delete(plan)
        self.assertEqual(result['channel_id'], OTHER)
        self.assertEqual(result['phase'], 'verified')
        self.assertEqual(self.g.writes, [('DELETE', 'playlists', None)])
