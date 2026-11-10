import copy
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from inpose_batch.cache_preview import export_cache_preview
from inpose_batch.common import ContractError, encode_json
from inpose_batch.profiles import validate_context
from inpose_batch.snapshot import load_snapshot

FIXTURE=Path(__file__).parent/'fixtures/profiles'

class CacheReplayContractTests(unittest.TestCase):
    def test_missing_or_untrusted_cache_never_falls_back_to_db(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaisesRegex(ContractError,'trusted-cache'):
                export_cache_preview(temp,Path(temp)/'out','2026-11-01T00:00:00Z','UTC')
            with self.assertRaisesRegex(ContractError,'no DB fallback'):
                export_cache_preview(temp,Path(temp)/'out','2026-11-01T00:00:00Z','UTC',trusted=True)
            self.assertFalse((Path(temp)/'out').exists())

    def test_replay_records_unknown_watermark_without_claiming_synthetic_data(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)/'input';shutil.copytree(FIXTURE,root)
            m=json.loads((root/'manifest.json').read_text())
            m.update(schemaVersion='cache-replay-snapshot-v1',kind='cache-replay')
            for source in m['sources'].values():source.update(completeThrough=None,watermarkMethod='unverified-cache-replay')
            (root/'manifest.json').write_bytes(encode_json(m))
            snapshot=load_snapshot(root/'manifest.json')
            self.assertEqual(snapshot.summary()['kind'],'cache-replay')
            self.assertIsNone(snapshot.summary()['sources']['feeds']['completeThrough'])
            c=json.loads((root/'context.json').read_text());c['inputSnapshotSha256']=snapshot.manifest_sha256
            for p in c['preferences']:p['inputSnapshotSha256']=snapshot.manifest_sha256
            with self.assertRaisesRegex(ContractError,'context'):validate_context(c,snapshot)
            c['schemaVersion']='cache-replay-profile-context-v1'
            validate_context(c,snapshot)
            m['sources']['feeds']['completeThrough']=m['cutoff']
            (root/'manifest.json').write_bytes(encode_json(m))
            with self.assertRaisesRegex(ContractError,'verified watermark'):load_snapshot(root/'manifest.json')

    def test_preview_image_urls_reject_unrelated_hosts_and_credentials(self):
        from inpose_batch.preview_images import checked_url
        self.assertEqual(checked_url('https://dh0a0n5mb7a83.cloudfront.net/kr/app/feed/a.jpg'),
                         'https://dh0a0n5mb7a83.cloudfront.net/kr/app/feed/a.jpg')
        for url in ['http://127.0.0.1/x', 'https://evil.example/x',
                    'https://user:secret@dh0a0n5mb7a83.cloudfront.net/x',
                    'https://dh0a0n5mb7a83.cloudfront.net:8080/x']:
            with self.assertRaises(ContractError): checked_url(url)
