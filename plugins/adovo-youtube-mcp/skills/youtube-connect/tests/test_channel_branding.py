"""Channel branding previews, transport boundaries and ambiguous writes with fake Google."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import struct
import unittest
import zlib

SKILL = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('branding_publication_fixture', SKILL / 'assets/connector/test_publication.py')
fixtures = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixtures)
pub, yt = fixtures.pub, fixtures.yt
CHANNEL, OTHER = fixtures.CHANNEL, fixtures.OTHER


def png(width=2560, height=1440):
    def chunk(kind, body):
        return struct.pack('>I', len(body)) + kind + body + struct.pack('>I', zlib.crc32(kind + body))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 0, 0, 0, 0)) +
            chunk(b'IDAT', zlib.compress(b'\0' * ((width + 1) * height))) + chunk(b'IEND', b''))


class Google(fixtures.FakeGoogle):
    def __init__(self):
        super().__init__()
        self.channel = {'id': CHANNEL, 'etag': '"channel-v1"', 'snippet': {'title': 'Fake channel'},
                        'brandingSettings': {'channel': {'title': 'Fake channel', 'description': 'Original',
                            'keywords': 'keep keywords', 'country': 'GB', 'defaultLanguage': 'en',
                            'unsubscribedTrailer': 'a' * 11, 'trackingAnalyticsAccountId': 'UA-FAKE'},
                            'image': {'bannerExternalUrl': 'https://yt3.googleusercontent.com/OLD=w2560'}},
                        'localizations': {'fr': {'title': 'Titre', 'description': 'Garder'}},
                        'status': {'selfDeclaredMadeForKids': False, 'privacyStatus': 'public'}}
        self.lost = False
        self.pending = False
        self.before_pending = None
        self.bad_banner_ack = False
        self.change_preserved_field = False

    def publication(self, operation, token, args):
        pub.validate_request(operation, token, args)
        self.operations.append((operation, deepcopy(args)))
        if operation == 'channel_branding':
            return {'items': [deepcopy(self.before_pending if self.pending else self.channel)]}
        if operation == 'channel_description':
            if args['etag'] != self.channel['etag']:
                raise pub.PublicationError('HTTP 412')
            old = deepcopy(self.channel['brandingSettings']['channel'])
            self.channel['brandingSettings']['channel'] = deepcopy(args['branding'])
            self.channel['brandingSettings']['channel'].setdefault('defaultLanguage', 'en')
            language = old.get('defaultLanguage')
            alias = {'title': self.channel['snippet']['title'], 'description': old.get('description', '')}
            if language and self.channel['localizations'].get(language) == alias:
                self.channel['localizations'][language]['description'] = args['branding']['description']
        elif operation == 'channel_banner':
            pub.asset(self.uploads, args['file']['name'], kind='banner', expected=args['file'])
            self.channel['brandingSettings']['image']['bannerExternalUrl'] = 'https://yt3.googleusercontent.com/NEW=w2560'
        else:
            raise AssertionError(operation)
        self.channel['etag'] = '"channel-v2"'
        if self.change_preserved_field:
            self.channel['brandingSettings']['channel']['keywords'] = 'Concurrent change'
        if self.lost:
            raise pub.PublicationError('Fake lost response after write')
        return {'url': 'https://untrusted.example/NEW' if self.bad_banner_ack else 'https://yt3.ggpht.com/NEW=s0'} if operation == 'channel_banner' else deepcopy(self.channel)


class BrandingTests(unittest.TestCase):
    file = fixtures.PublicationTests.file
    tearDown = fixtures.PublicationTests.tearDown

    def setUp(self):
        fixtures.PublicationTests.setUp(self)
        self.google = Google()
        self.google.uploads = self.uploads
        self.youtube.google = self.google
        self.file('banner.png', png())
        self.grant = (self.private / (CHANNEL + '.json')).read_bytes()

    def apply(self, plan, channel=CHANNEL, confirmation=None):
        return self.publisher.apply_channel_update(channel, plan['plan_id'], confirmation or plan['confirmation_hash'])

    def writes(self):
        return [value for value in self.google.operations if value[0] != 'channel_branding']

    def test_read_checks_owner_and_returns_branding_without_credentials(self):
        value = self.publisher.channel_branding(CHANNEL)
        self.assertEqual(value['channel']['description'], 'Original')
        self.assertEqual(self.writes(), [])
        self.assertNotIn('FAKE_BEARER', json.dumps(value))
        self.google.channel['id'] = OTHER
        with self.assertRaises(pub.PublicationError):
            self.publisher.channel_branding(CHANNEL)

    def test_description_preview_preserves_all_other_fields_and_uploads_nothing(self):
        plan = self.publisher.prepare_channel_update(CHANNEL, description='New description')
        before, after = plan['review']['before'], plan['review']['after']
        self.assertEqual(after['channel'], {**before['channel'], 'description': 'New description'})
        for key in ('title', 'status', 'banner_url', 'localizations'):
            self.assertEqual(before[key], after[key])
        self.assertEqual(self.writes(), [])

    def test_description_apply_readback_repeated_plan_and_grants(self):
        plan = self.publisher.prepare_channel_update(CHANNEL, description='New description')
        self.assertEqual(self.apply(plan)['phase'], 'complete')
        self.assertEqual(self.apply(plan)['phase'], 'complete')
        self.assertEqual(len(self.writes()), 1)
        self.assertEqual(self.writes()[0][0], 'channel_description')
        self.assertEqual((self.private / (CHANNEL + '.json')).read_bytes(), self.grant)

    def test_empty_description_and_noop_are_distinct(self):
        no_change = self.publisher.prepare_channel_update(CHANNEL, description='Original')
        self.assertEqual(self.apply(no_change)['receipt']['changed_fields'], [])
        self.assertEqual(self.writes(), [])
        clear = self.publisher.prepare_channel_update(CHANNEL, description='')
        self.assertEqual(self.apply(clear)['phase'], 'complete')
        self.assertEqual(self.google.channel['brandingSettings']['channel']['description'], '')

    def test_mutually_exclusive_fields_and_invalid_description_are_rejected(self):
        for args in ({}, {'description': 'x', 'banner_file': 'banner.png'},
                     {'description': 'x' * 1001}, {'description': '\x00'}, {'description': False}):
            with self.subTest(args=args), self.assertRaises(pub.PublicationError):
                self.publisher.prepare_channel_update(CHANNEL, **args)
        self.assertEqual(self.google.operations, [])

    def test_wrong_channel_confirmation_and_read_only_scope_block_writes(self):
        plan = self.publisher.prepare_channel_update(CHANNEL, description='New')
        for channel, digest in ((OTHER, plan['confirmation_hash']), (CHANNEL, '0' * 64)):
            with self.assertRaises(pub.PublicationError):
                self.apply(plan, channel, digest)
        yt.private_write(self.private / (CHANNEL + '.json'), {'scopes': sorted(yt.SCOPES)})
        with self.assertRaises(pub.PublicationError):
            self.apply(plan)
        self.assertEqual(self.writes(), [])

    def test_changed_etag_or_metadata_blocks_stale_preview(self):
        for field in ('etag', 'keywords'):
            with self.subTest(field=field):
                plan = self.publisher.prepare_channel_update(CHANNEL, description='New')
                if field == 'etag':
                    self.google.channel['etag'] = '"elsewhere"'
                else:
                    self.google.channel['brandingSettings']['channel']['keywords'] = 'Elsewhere'
                with self.assertRaises(pub.PublicationError):
                    self.apply(plan)
        self.assertEqual(self.writes(), [])

    def test_tampered_plan_is_rejected_before_write(self):
        plan = self.publisher.prepare_channel_update(CHANNEL, description='New')
        path, unused = self.publisher.branding_paths(plan['plan_id'])
        saved = yt.private_read(path)
        saved['review']['after']['channel']['description'] = 'Tampered'
        yt.private_write(path, saved)
        with self.assertRaises(pub.PublicationError):
            self.apply(plan)
        self.assertEqual(self.writes(), [])

    def test_lost_description_response_is_verified_without_resending(self):
        plan = self.publisher.prepare_channel_update(CHANNEL, description='New')
        self.google.lost = True
        with self.assertRaises(pub.PublicationError):
            self.apply(plan)
        self.assertEqual(self.apply(plan)['phase'], 'complete')
        self.assertEqual(len(self.writes()), 1)

    def test_default_language_and_redundant_localization_normalization(self):
        self.google.channel['localizations']['en'] = {'title': 'Fake channel', 'description': 'Original'}
        plan = self.publisher.prepare_channel_update(CHANNEL, description='New')
        self.assertEqual(self.apply(plan)['phase'], 'complete')
        self.assertEqual(self.google.channel['localizations']['fr']['description'], 'Garder')
        self.google.channel['brandingSettings']['channel'].pop('defaultLanguage')
        self.google.channel['localizations'].pop('en')
        plan = self.publisher.prepare_channel_update(CHANNEL, description='More')
        self.assertEqual(self.apply(plan)['phase'], 'complete')

    def test_banner_preview_acceptance_url_readback_and_duplicate_prevention(self):
        plan = self.publisher.prepare_channel_update(CHANNEL, banner_file='banner.png')
        self.assertEqual(self.writes(), [])
        self.assertEqual(plan['review']['banner']['mime'], 'image/png')
        self.assertTrue(plan['review']['verification_limits'])
        receipt = self.apply(plan)['receipt']
        self.assertFalse(receipt['pixels_verified'])
        self.assertTrue(receipt['api_accepted'])
        self.assertEqual(receipt['banner_sha256'], plan['review']['banner']['sha256'])
        self.assertEqual(self.apply(plan)['phase'], 'complete')
        self.assertEqual(len(self.writes()), 1)
        self.assertEqual((self.private / (CHANNEL + '.json')).read_bytes(), self.grant)

    def test_lost_banner_acknowledgment_is_uncertain_and_never_resent(self):
        plan = self.publisher.prepare_channel_update(CHANNEL, banner_file='banner.png')
        self.google.lost = True
        with self.assertRaises(pub.PublicationError):
            self.apply(plan)
        for unused in range(2):
            self.assertEqual(self.apply(plan)['phase'], 'uncertain')
        self.assertEqual(len(self.writes()), 1)

    def test_unrecognized_banner_acknowledgment_is_not_followed_or_resent(self):
        plan = self.publisher.prepare_channel_update(CHANNEL, banner_file='banner.png')
        self.google.bad_banner_ack = True
        with self.assertRaises(pub.PublicationError):
            self.apply(plan)
        self.assertEqual(self.apply(plan)['phase'], 'uncertain')
        self.assertEqual(len(self.writes()), 1)

    def test_pending_banner_readback_retries_only_reads(self):
        plan = self.publisher.prepare_channel_update(CHANNEL, banner_file='banner.png')
        self.google.before_pending = deepcopy(self.google.channel)
        self.google.pending = True
        self.assertEqual(self.apply(plan)['phase'], 'verifying')
        self.google.pending = False
        self.assertEqual(self.apply(plan)['phase'], 'complete')
        self.assertEqual(len(self.writes()), 1)

    def test_concurrent_change_of_another_field_is_not_reported_verified(self):
        plan = self.publisher.prepare_channel_update(CHANNEL, banner_file='banner.png')
        self.google.change_preserved_field = True
        self.assertEqual(self.apply(plan)['phase'], 'verifying')
        self.assertEqual(self.apply(plan)['phase'], 'verifying')
        self.assertEqual(len(self.writes()), 1)

    def test_modified_symlinked_oversize_and_wrong_shape_banners_are_rejected(self):
        plan = self.publisher.prepare_channel_update(CHANNEL, banner_file='banner.png')
        self.file('banner.png', png(2048, 1152))
        with self.assertRaises(pub.PublicationError):
            self.apply(plan)
        for name, data in [('small.png', png(16, 9)), ('square.png', png(2048, 2048)),
                           ('bad.png', b'\x89PNG\r\n\x1a\nBAD'), ('large.png', b'x' * (6 * 1024**2 + 1))]:
            self.file(name, data)
            with self.subTest(name=name), self.assertRaises(pub.PublicationError):
                self.publisher.prepare_channel_update(CHANNEL, banner_file=name)
        (self.uploads / 'link.png').symlink_to(self.uploads / 'banner.png')
        with self.assertRaises(pub.PublicationError):
            self.publisher.prepare_channel_update(CHANNEL, banner_file='link.png')
        self.assertEqual(self.writes(), [])

    def test_unknown_preserved_channel_fields_fail_closed(self):
        self.google.channel['brandingSettings']['channel']['newWritableField'] = 'keep'
        with self.assertRaises(pub.PublicationError):
            self.publisher.prepare_channel_update(CHANNEL, description='New')
        self.assertEqual(self.writes(), [])

    def test_jpeg_and_png_header_dimensions_and_crc(self):
        self.assertEqual(pub.banner_dimensions(png()), {'width': 2560, 'height': 1440})
        jpeg = b'\xff\xd8\xff\xc0' + struct.pack('>HBHHB', 11, 8, 1440, 2560, 1) + b'\x01\x11\x00'
        self.assertEqual(pub.banner_dimensions(jpeg), {'width': 2560, 'height': 1440})
        corrupt = bytearray(png());corrupt[32] ^= 1
        with self.assertRaises(pub.PublicationError):
            pub.banner_dimensions(bytes(corrupt))

    def test_broker_rejects_title_profile_arbitrary_fields_and_crlf(self):
        for operation, args in [('channel_title', {'channel_id': CHANNEL}),
             ('channel_banner', {'channel_id': CHANNEL, 'url': 'https://untrusted.example/x'}),
             ('channel_description', {'channel_id': CHANNEL, 'branding': {'description': 'x', 'title': 'Forbidden'}, 'etag': 'x'}),
             ('channel_description', {'channel_id': CHANNEL, 'branding': {'description': 'x'}, 'etag': 'x\r\nHost: untrusted'})]:
            with self.subTest(operation=operation), self.assertRaises(pub.PublicationError):
                pub.validate_request(operation, 'FAKE', args)

    def test_transport_pins_owner_read_description_body_and_banner_channel(self):
        class Response:
            status = 200
            body = {}
            def read(self, limit):
                return json.dumps(self.body).encode()
        class Connection:
            def __init__(self):
                self.response = Response()
            def request(self, method, path, body=None, headers=None):
                self.sent = (method, path, body, headers)
            def getresponse(self):
                return self.response
            def close(self):
                pass
        conn = Connection()
        conn.response.body = {'items': [deepcopy(self.google.channel)]}
        pub.handle_request('channel_branding', 'FAKE', {'channel_id': CHANNEL}, self.uploads, lambda: conn)
        self.assertEqual(conn.sent[0], 'GET')
        self.assertIn('mine=true', conn.sent[1])
        args = {'channel_id': CHANNEL, 'branding': {'description': 'New', 'keywords': 'keep'}, 'etag': 'channel-v1'}
        pub.handle_request('channel_description', 'FAKE', args, self.uploads, lambda: conn)
        self.assertEqual(conn.sent[0:2], ('PUT', '/youtube/v3/channels?part=brandingSettings'))
        self.assertEqual(conn.sent[3]['If-Match'], '"channel-v1"')
        self.assertEqual(json.loads(conn.sent[2]), {'id': CHANNEL, 'brandingSettings': {'channel': args['branding']}})
        value = pub.asset(self.uploads, 'banner.png', kind='banner')
        pub.handle_request('channel_banner', 'FAKE', {'channel_id': CHANNEL, 'file': value}, self.uploads, lambda: conn)
        self.assertEqual(conn.sent[0], 'POST')
        self.assertIn('/upload/youtube/v3/channelBanners/insert?channelId=' + CHANNEL, conn.sent[1])
        self.assertNotIn('If-Match', conn.sent[3])
        self.assertEqual(conn.sent[2], (self.uploads / 'banner.png').read_bytes())

    def test_channel_lock_serializes_distinct_plans(self):
        plan = self.publisher.prepare_channel_update(CHANNEL, description='New')
        lock = pub.hashlib.sha256(('channel-branding-lock\n' + CHANNEL).encode()).hexdigest()
        with self.publisher.locked(lock), self.assertRaises(pub.PublicationError):
            self.apply(plan)
        self.assertEqual(self.writes(), [])


if __name__ == '__main__':
    unittest.main()
