import copy
from pathlib import Path
import unittest

from inpose_batch.common import ContractError, digest, encode_json, read_json
from inpose_batch.distribution import UniformPreferenceScorer, load_preference, validate_preference
from inpose_batch.feed_selector import FeedSelector, allocate_slots
from inpose_batch.offline import recommend, select_from_preference
from inpose_batch.snapshot import load_snapshot

FIXTURES = Path(__file__).resolve().parent / "fixtures"


class SelectorTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = load_snapshot(FIXTURES / "synthetic/manifest.json")
        self.preference = UniformPreferenceScorer().score(self.snapshot, "1")

    def test_existing_uniform_result_is_byte_for_byte_unchanged(self):
        self.assertEqual(digest(encode_json(recommend(self.snapshot, "1", 8))),
                         "c362a68300f765687dfa21de8fb9b8e096293ddb09cae247024d00c8f07f1b4a")

    def test_weighted_fixture_matches_reviewable_expected_result(self):
        preference, _ = load_preference(FIXTURES / "selection/weighted-preference.json")
        expected, _ = read_json(FIXTURES / "selection/weighted-expected.json")
        self.assertEqual(select_from_preference(self.snapshot, preference, 5), expected)
        self.assertEqual([c["requested"] for c in expected["selection"]["slots"]], [3, 2, 0])
        self.assertEqual([r["targetId"] for r in expected["items"]], ["101", "104", "102", "112", "110"])

    def test_largest_remainder_is_exact_and_ties_use_cluster_id(self):
        coordinates = [{"clusterId": 8, "weight": 0.1}, {"clusterId": 2, "weight": 0.1}, {"clusterId": 5, "weight": 0.1}]
        self.assertEqual(allocate_slots(coordinates, 2), {8: 0, 2: 1, 5: 1})
        for n in (1, 7, 20, 499, 500):
            self.assertEqual(sum(allocate_slots(coordinates, n).values()), n)

    def test_slot_allocator_rejects_empty_zero_and_duplicate_inputs(self):
        for coordinates in ([], [{"clusterId": 0, "weight": 0}],
                            [{"clusterId": 0, "weight": 0.5}] * 2):
            with self.subTest(coordinates=coordinates), self.assertRaises(ContractError):
                allocate_slots(coordinates, 10)

    def test_zero_sum_negative_nan_infinite_boolean_and_duplicates_rejected(self):
        for weight in (0, -1, float("nan"), float("inf"), True, 0.2):
            p = copy.deepcopy(self.preference)
            p["coordinates"][0]["weight"] = weight
            with self.subTest(weight=weight), self.assertRaises(ContractError):
                validate_preference(p)
        p = copy.deepcopy(self.preference)
        p["coordinates"][0]["clusterId"] = 1
        with self.assertRaisesRegex(ContractError, "duplicate"):
            validate_preference(p)

    def test_missing_distribution_is_not_treated_as_known_zero(self):
        p = {**self.preference, "status": "missing", "coordinates": [], "missingReason": "no-input"}
        result = FeedSelector().select(self.snapshot, p, 5)
        self.assertEqual(result["fallbackReason"], "missing-preference")
        self.assertEqual(result["items"], [])
        self.assertEqual(result["selection"]["searchedRows"], 0)
        self.assertEqual(result["selection"]["shortfall"], 5)
        with self.assertRaises(ContractError):
            validate_preference({**p, "status": "ready", "missingReason": None})

    def test_incompatible_snapshot_k_cluster_version_hash_and_h_are_rejected(self):
        for key, value in (("k", 500), ("clusterVersion", "other-v1"), ("inputSnapshotSha256", "0" * 64), ("kind", "h")):
            with self.subTest(key=key), self.assertRaises(ContractError):
                FeedSelector().select(self.snapshot, {**self.preference, key: value})

    def test_top50_renormalization_preserves_full_p_and_input_order(self):
        self.snapshot.manifest["k"] = 1000
        p = UniformPreferenceScorer().score(self.snapshot, "1")
        original = copy.deepcopy(p)
        result = FeedSelector().select(self.snapshot, p, 500)
        self.assertEqual(p, original)
        self.assertEqual(len(p["coordinates"]), 1000)
        self.assertAlmostEqual(result["retainedMass"], 0.05)
        self.assertEqual(sum(s["requested"] for s in result["selection"]["slots"]), 500)
        p["coordinates"].reverse()
        self.snapshot.feeds.reverse()
        self.assertEqual(result, FeedSelector().select(self.snapshot, p, 500))

    def test_sparse_full_distribution_does_not_invent_zero_weight_search_clusters(self):
        p = {**self.preference, "coordinates": [{"clusterId": 2, "weight": 1.0}]}
        result = FeedSelector().select(self.snapshot, p, 10)
        self.assertEqual(result["selection"]["searchClusterCount"], 1)
        self.assertEqual([r["targetId"] for r in result["items"]], ["105"])

    def test_owner_cap_applies_across_clusters_and_refill(self):
        for row in self.snapshot.feeds:
            row["ownerUserId"] = "2"
        result = FeedSelector().select(self.snapshot, self.preference, 8)
        self.assertEqual(len(result["items"]), 2)
        self.assertEqual(result["selection"]["shortfall"], 6)


if __name__ == "__main__":
    unittest.main()
