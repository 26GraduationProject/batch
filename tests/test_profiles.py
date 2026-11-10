import copy
from dataclasses import replace
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from inpose_batch.common import ContractError, digest, encode_json
from inpose_batch.dashboard import make_server
from inpose_batch.media import load_media
from inpose_batch.profiles import PortfolioDistributionBuilder, ProfileRecommender, load_context, validate_context
from inpose_batch.snapshot import load_snapshot

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'tests/fixtures/profiles'


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = load_snapshot(FIXTURE / 'manifest.json')
        self.context, self.sha = load_context(FIXTURE / 'context.json', self.snapshot)

    def run_profile(self, viewer='1', limit=20):
        return ProfileRecommender(self.snapshot, self.context).recommend(viewer, limit)

    def test_direction_changes_rank_on_the_same_candidates(self):
        r = self.run_profile()
        self.assertEqual([x['targetId'] for x in r['forward']], ['2','3','6','4','5','11'])
        self.assertEqual([x['targetId'] for x in r['reciprocal']], ['3','6','2','4','5','11'])
        self.assertEqual(set(r['selection']['candidateIds']), {x['targetId'] for x in r['forward']})
        self.assertEqual({x['targetId'] for x in r['forward']}, {x['targetId'] for x in r['reciprocal']})
        first = r['reciprocal'][0]
        self.assertAlmostEqual(first['forward'], .44)
        self.assertAlmostEqual(first['reverse'], 1)
        self.assertAlmostEqual(first['score'], .44 ** .5)

    def test_invalid_revision_deleted_and_ineligible_profiles_excluded_from_h(self):
        distributions = PortfolioDistributionBuilder().build(self.snapshot, self.context)['distributions']
        h = {r['userId']:r for r in distributions}
        self.assertEqual(h['3']['sourceCount'], 5)
        self.assertEqual(h['3']['coordinates'], [{'clusterId':0,'weight':.4},{'clusterId':1,'weight':.6}])
        self.assertEqual(h['7']['status'], 'missing')
        self.assertEqual(h['5']['missingReason'], 'no-eligible-portfolio')
        self.assertIsNone(h['3']['confidence'])

    def test_duplicate_feed_cannot_bias_portfolio(self):
        self.snapshot.feeds.append(copy.deepcopy(self.snapshot.feeds[0]))
        with self.assertRaisesRegex(ContractError, 'duplicate feedId'):
            self.run_profile()

    def test_normalized_h_is_invariant_to_replicated_portfolio_composition(self):
        before = ProfileRecommender(self.snapshot, self.context).h['3']['coordinates']
        for row in list(self.snapshot.feeds):
            if row['ownerUserId'] == '3':
                self.snapshot.feeds.append({**row, 'feedId': str(int(row['feedId'])+1000)})
        self.assertEqual(ProfileRecommender(self.snapshot, self.context).h['3']['coordinates'], before)

    def test_known_zero_does_not_become_missing_or_metadata(self):
        r = {x['targetId']:x for x in self.run_profile()['reciprocal']}
        self.assertEqual(r['4']['forward'], 0)
        self.assertEqual(r['4']['score'], 0)
        self.assertEqual(r['4']['scoreMode'], 'reciprocal')
        self.assertIsNone(r['5']['forward'])
        self.assertEqual(r['5']['scoreMode'], 'metadata')

    def test_missing_reverse_uses_forward(self):
        row = next(x for x in self.run_profile()['reciprocal'] if x['targetId']=='6')
        self.assertIsNone(row['reverse'])
        self.assertEqual(row['scoreMode'], 'forward-only')
        self.assertAlmostEqual(row['score'], .2)

    def test_missing_viewer_p_uses_bounded_metadata_candidates(self):
        r = self.run_profile('11')
        self.assertEqual(r['selection']['clusterRows'], 0)
        self.assertGreater(r['selection']['candidateCount'], 0)
        self.assertTrue(all(x['scoreMode']=='metadata' for x in r['reciprocal']))

    def test_missing_viewer_h_preserves_forward_policy(self):
        self.snapshot.feeds[:] = [f for f in self.snapshot.feeds if f['ownerUserId']!='1']
        r = self.run_profile()
        self.assertTrue(all(x['scoreMode']!='reciprocal' for x in r['reciprocal']))
        self.assertEqual([x['targetId'] for x in r['forward']], [x['targetId'] for x in r['reciprocal']])

    def test_both_block_directions_language_and_self_are_excluded(self):
        ids = set(self.run_profile()['selection']['candidateIds'])
        self.assertFalse(ids & {'1','7','8','9','10'})

    def test_candidate_snapshot_exclusion_is_also_honored(self):
        self.snapshot.viewers[1]['excludedUserIds'] = ['1']
        self.assertNotIn('2', self.run_profile()['selection']['candidateIds'])

    def test_representative_is_visible_current_and_owned_by_candidate(self):
        r = self.run_profile()
        row = next(x for x in r['reciprocal'] if x['targetId']=='3')
        self.assertEqual(row['representativeFeedId'], '209')
        self.assertIsNone(next(x for x in r['reciprocal'] if x['targetId']=='5')['representativeFeedId'])

    def test_missing_p_must_be_explicit_not_omitted(self):
        self.context['preferences'].pop()
        with self.assertRaisesRegex(ContractError, 'every profile user'):
            self.run_profile()

    def test_snapshot_and_cluster_mismatch_fail_closed(self):
        for key, value in [('inputSnapshotSha256','0'*64),('k',1000),('clusterVersion','other')]:
            for target in ('context','preference'):
                c = copy.deepcopy(self.context)
                obj = c if target=='context' else c['preferences'][0]
                obj[key] = value
                with self.subTest(key=key,target=target), self.assertRaises(ContractError):
                    validate_context(c,self.snapshot)

    def test_duplicate_unknown_users_and_invalid_weights_rejected(self):
        for mutate in (lambda c:c['users'].append(c['users'][0]),
                       lambda c:c['preferences'].append(c['preferences'][0]),
                       lambda c:c['preferences'][0].update(userId='999'),
                       lambda c:c['preferences'][0]['coordinates'][0].update(weight=float('nan'))):
            c = copy.deepcopy(self.context); mutate(c)
            with self.assertRaises(ContractError): validate_context(c,self.snapshot)

    def test_unknown_ineligible_viewers_and_invalid_limit_rejected(self):
        for uid,limit in [('999',20),('7',20),('1',0),('1',501),('1',True)]:
            with self.subTest(uid=uid,limit=limit), self.assertRaises(ContractError):
                self.run_profile(uid,limit)

    def test_order_is_stable_and_inputs_are_not_mutated(self):
        original = copy.deepcopy(self.context)
        r = self.run_profile()
        self.assertEqual(original, self.context)
        self.context['users'].reverse(); self.context['preferences'].reverse(); self.snapshot.feeds.reverse()
        self.assertEqual(self.run_profile(),r)

    def test_search_top50_does_not_truncate_scoring_coordinates(self):
        self.snapshot.manifest['k'] = 60
        self.context['k'] = 60
        for p in self.context['preferences']: p['k'] = 60
        p = self.context['preferences'][0]
        p['coordinates'] = [{'clusterId':i,'weight':1/60} for i in range(60)]
        for feed in self.snapshot.feeds:
            if feed['ownerUserId']=='2': feed['clusterId']=59
        r = self.run_profile()
        row = next(x for x in r['forward'] if x['targetId']=='2')
        self.assertEqual(row['candidateSource'],'metadata-fallback')
        self.assertAlmostEqual(row['forward'],1/60)
        self.assertEqual(len(r['preference']['coordinates']),60)
        self.assertEqual(r['selection']['searchClusterCount'],50)

    def test_budget_and_candidate_caps_with_many_users(self):
        template = self.context['users'][1]
        preference = self.context['preferences'][1]
        feed = self.snapshot.feeds[1]
        for i in range(100,900):
            uid=str(i)
            self.context['users'].append({**template,'userId':uid})
            self.context['preferences'].append({**preference,'userId':uid})
            self.snapshot.feeds.append({**feed,'feedId':str(1000+i),'ownerUserId':uid})
        r = self.run_profile(limit=500)
        self.assertEqual(r['selection']['candidateCount'],500)
        self.assertLessEqual(r['selection']['clusterRows'],200)
        self.assertLessEqual(r['selection']['searchedRows'],5000)
        self.assertEqual(len(r['forward']),500)
        self.assertEqual(len(r['reciprocal']),500)

    def test_exhausted_cluster_budget_cannot_be_extended_by_fallback(self):
        self.snapshot.manifest['k']=50;self.context['k']=50
        coords=[{'clusterId':i,'weight':.02} for i in range(50)]
        for p in self.context['preferences']:p['k']=50
        self.context['preferences'][0]['coordinates']=coords
        template=self.context['users'][1]; preference=self.context['preferences'][1]; feed=self.snapshot.feeds[1]
        for i in range(100,200):
            uid=str(i)
            self.context['users'].append({**template,'userId':uid,'languageId':'2'})
            self.context['preferences'].append({**preference,'userId':uid})
            for c in range(50):
                self.snapshot.feeds.append({**feed,'feedId':str(10000+i*50+c),'ownerUserId':uid,'clusterId':c})
        r=self.run_profile()
        self.assertEqual(r['selection']['searchedRows'],5000)
        self.assertEqual(r['selection']['fallbackRows'],0)

    def test_cli_produces_reproducible_json_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            output=Path(temp)/'result.json'
            cmd=[sys.executable,'-m','inpose_batch','recommend-profiles','--snapshot',str(FIXTURE/'manifest.json'),
                 '--context',str(FIXTURE/'context.json'),'--viewer-id','1','--output',str(output)]
            first=subprocess.run(cmd,cwd=ROOT,capture_output=True)
            self.assertEqual(first.returncode,0,first.stderr)
            self.assertEqual(output.read_bytes(),first.stdout)
            self.assertEqual(json.loads(first.stdout)['profileContextSha256'],self.sha)
            self.assertEqual(subprocess.run(cmd,cwd=ROOT,capture_output=True).returncode,2)


class DashboardTests(unittest.TestCase):
    setUp = ProfileTests.setUp
    def test_http_examples_errors_download_and_no_arbitrary_file_access(self):
        server=make_server(self.snapshot,self.context,self.sha,0)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            base=f'http://127.0.0.1:{server.server_port}'
            with urlopen(base) as r:
                self.assertIn('추천 실험실',r.read().decode())
                self.assertIn("frame-ancestors 'none'",r.headers['Content-Security-Policy'])
            data=json.load(urlopen(base+'/api/recommend?viewerId=1&limit=6'))
            self.assertEqual(data['reciprocal'][0]['targetId'],'3')
            self.assertFalse(json.load(urlopen(base+'/api/meta'))['databaseAccess'])
            self.assertFalse({x['ownerUserId'] for x in data['feeds']['items']} & {'7','8','9','10'})
            self.assertTrue(all(x['portfolioImageUrl'] is None for x in data['reciprocal']))
            for path in ['/../pyproject.toml','/api/recommend?viewerId=bad','/api/recommend?viewerId=1&limit=501']:
                with self.assertRaises(HTTPError):urlopen(base+path)
            with self.assertRaises(HTTPError) as exc:
                urlopen(Request(base,headers={'Host':'evil.example'}))
            self.assertEqual(exc.exception.code,403)
        finally:
            server.shutdown();server.server_close();thread.join()

class MediaTests(unittest.TestCase):
    setUp = ProfileTests.setUp

    def test_local_images_require_known_ids_hash_and_contained_paths(self):
        import base64
        png = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=')
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root/'photo.png').write_bytes(png)
            manifest = {'schemaVersion':'local-media-v1','inputSnapshotSha256':self.snapshot.manifest_sha256,
                        'feedImages':[{'feedId':'209','path':'photo.png','sha256':digest(png)}],
                        'profileImages':[{'userId':'3','path':'photo.png','sha256':digest(png)}]}
            path = root/'media.json'
            path.write_bytes(encode_json(manifest))
            images, sha = load_media(path,self.snapshot,self.context)
            self.assertEqual(images['/media/feed/209'],('image/png',png))
            self.assertEqual(images['/media/profile/3'],('image/png',png))
            self.assertEqual(sha,digest(path.read_bytes()))
            for key, value in [('feedId','999'),('path','../photo.png'),('sha256','0'*64)]:
                bad=copy.deepcopy(manifest);bad['feedImages'][0][key]=value
                path.write_bytes(encode_json(bad))
                with self.subTest(key=key),self.assertRaises(ContractError):load_media(path,self.snapshot,self.context)
            bad=copy.deepcopy(manifest);bad['feedImages'][0]['path']='bad.svg'
            (root/'bad.svg').write_text('<svg/>');bad['feedImages'][0]['sha256']=digest(b'<svg/>')
            path.write_bytes(encode_json(bad))
            with self.assertRaisesRegex(ContractError,'JPEG, PNG'):
                load_media(path,self.snapshot,self.context)
