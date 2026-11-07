import copy
import importlib
import io
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from inpose_batch.cli import main
from inpose_batch.common import ContractError, digest, encode_json, read_json
from inpose_batch.offline import recommend
from inpose_batch.snapshot import load_snapshot

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/synthetic"


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "snapshot"
        shutil.copytree(FIXTURE, self.root)
        self.path = self.root / "manifest.json"
        self.manifest = json.loads(self.path.read_text())

    def save(self):
        self.path.write_bytes(encode_json(self.manifest))

    def replace_rows(self, key, rows):
        raw = encode_json(rows)
        (self.root / f"{key}.json").write_bytes(raw)
        self.manifest["sources"][key].update(sha256=digest(raw), rowCount=len(rows))
        self.save()

    def test_fixture_preserves_watermark_and_accepts_old_replay(self):
        self.manifest["sources"]["feeds"]["completeThrough"] = "2026-11-04T00:00:00Z"
        self.save()
        snapshot = load_snapshot(self.path)
        self.assertEqual(snapshot.summary()["sources"]["feeds"]["completeThrough"], "2026-11-04T00:00:00Z")
        self.assertEqual(len(snapshot.feeds), 12)

    def test_empty_source_can_have_a_complete_watermark(self):
        self.replace_rows("feeds", [])
        result = recommend(load_snapshot(self.path), "1", 5)
        self.assertEqual(result["items"], [])
        self.assertEqual(result["selection"]["shortfall"], 5)

    def test_missing_watermark_is_not_replaced_with_file_time(self):
        del self.manifest["sources"]["feeds"]["completeThrough"]
        self.save()
        with self.assertRaisesRegex(ContractError, "expected fields"):
            load_snapshot(self.path)

    def test_checksum_and_count_are_checked(self):
        for field, value, message in [("sha256", "0" * 64, "checksum"), ("rowCount", 99, "rowCount")]:
            with self.subTest(field=field):
                original = copy.deepcopy(self.manifest)
                self.manifest["sources"]["feeds"][field] = value
                self.save()
                with self.assertRaisesRegex(ContractError, message):
                    load_snapshot(self.path)
                self.manifest = original

    def test_paths_cannot_escape_snapshot_even_via_symlink(self):
        outside = Path(self.temp.name) / "outside.json"
        outside.write_text("[]")
        (self.root / "linked.json").symlink_to(outside)
        for value in ["../outside.json", str(outside), "linked.json"]:
            with self.subTest(path=value):
                self.manifest["sources"]["feeds"]["path"] = value
                self.save()
                with self.assertRaises(ContractError):
                    load_snapshot(self.path)

    def test_invalid_feed_rows_are_rejected(self):
        original = json.loads((self.root / "feeds.json").read_text())
        for key, value in [("feedId", None), ("feedId", 101), ("clusterId", 3),
                           ("clusterId", True), ("eligible", 1),
                           ("feedCreatedAt", "2026-11-07T00:00:00Z"),
                           ("feedCreatedAt", "2026-11-06T00:00:00")]:
            with self.subTest(key=key, value=value):
                rows = copy.deepcopy(original)
                rows[0][key] = value
                self.replace_rows("feeds", rows)
                with self.assertRaises(ContractError):
                    load_snapshot(self.path)
        self.replace_rows("feeds", original + [original[0]])
        with self.assertRaisesRegex(ContractError, "duplicate feedId"):
            load_snapshot(self.path)

    def test_duplicate_viewer_and_exclusion_ids_are_rejected(self):
        viewer = {"userId": "1", "excludedFeedIds": [], "excludedUserIds": []}
        for rows in [[viewer, viewer], [{**viewer, "excludedFeedIds": ["1", "1"]}]]:
            with self.subTest(rows=rows):
                self.replace_rows("viewers", rows)
                with self.assertRaisesRegex(ContractError, "duplicate"):
                    load_snapshot(self.path)

    def test_schema_kind_cluster_and_watermark_order(self):
        for key, value in [("schemaVersion", "unknown"), ("kind", "production"), ("k", 0), ("k", 10001),
                           ("clusterVersion", "REQUIRED"), ("cutoff", "2026-11-08T00:00:00Z")]:
            with self.subTest(key=key):
                original = copy.deepcopy(self.manifest)
                self.manifest[key] = value
                self.save()
                with self.assertRaises(ContractError):
                    load_snapshot(self.path)
                self.manifest = original
        self.manifest["sources"]["feeds"]["completeThrough"] = "2026-11-08T00:00:00Z"
        self.save()
        with self.assertRaisesRegex(ContractError, "order"):
            load_snapshot(self.path)

    def test_ambiguous_and_nonfinite_json_are_rejected(self):
        for raw in [b'{"x":1,"x":2}', b'{"x":NaN}', b'{"x":Infinity}', b'\xff']:
            self.path.write_bytes(raw)
            with self.assertRaises(ContractError):
                read_json(self.path)


class RecommendationTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = load_snapshot(FIXTURE / "manifest.json")

    def test_expected_order_and_full_distribution(self):
        result = recommend(self.snapshot, "1", 8)
        self.assertEqual([r["targetId"] for r in result["items"]], ["101", "104", "102", "105", "112", "110"])
        self.assertEqual(result["selection"]["shortfall"], 2)
        self.assertEqual(result["selection"]["searchedRows"], 12)
        self.assertAlmostEqual(sum(c["weight"] for c in result["preference"]["coordinates"]), 1)
        self.assertFalse(result["legacyReproduction"])

    def test_input_order_does_not_change_result(self):
        before = recommend(self.snapshot, "1", 8)
        self.snapshot.feeds.reverse()
        self.assertEqual(before, recommend(self.snapshot, "1", 8))

    def test_shortfall_is_filled_within_existing_candidate_budget(self):
        self.snapshot.feeds[:] = [r for r in self.snapshot.feeds if r["feedId"] in {"101", "102", "110"}]
        result = recommend(self.snapshot, "1", 3)
        self.assertEqual([r["targetId"] for r in result["items"]], ["101", "102", "110"])
        self.assertEqual(result["selection"]["shortfall"], 0)

    def test_numeric_id_tie_breaking(self):
        template = self.snapshot.feeds[0]
        self.snapshot.feeds[:] = [{**template, "feedId": fid} for fid in ["9", "10"]]
        self.assertEqual([r["targetId"] for r in recommend(self.snapshot, "1", 2)["items"]], ["10", "9"])

    def test_search_is_capped_before_eligibility_filtering(self):
        template = self.snapshot.feeds[0]
        self.snapshot.feeds[:] = [
            {**template, "feedId": str(1000 + i), "eligible": i == 0} for i in range(101)
        ]
        result = recommend(self.snapshot, "1", 1)
        self.assertEqual(result["items"], [])  # The only eligible row is outside the 100-row budget.
        self.assertEqual(result["selection"]["searchedRows"], 100)

    def test_full_p_is_preserved_while_search_uses_only_top_50(self):
        self.snapshot.manifest["k"] = 1000
        result = recommend(self.snapshot, "1", 500)
        self.assertEqual(len(result["preference"]["coordinates"]), 1000)
        self.assertEqual(result["selection"]["searchClusterCount"], 50)
        self.assertEqual(sum(s["requested"] for s in result["selection"]["slots"]), 500)

    def test_missing_viewer_and_invalid_limits_fail(self):
        for viewer, limit in [("999", 20), ("1", 0), ("1", 501), ("1", True)]:
            with self.subTest(viewer=viewer, limit=limit):
                with self.assertRaises(ContractError):
                    recommend(self.snapshot, viewer, limit)


class CLITests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, "-m", "inpose_batch", *args], cwd=ROOT,
                              env={"PATH": os.environ.get("PATH", "")}, capture_output=True, text=True)

    def test_commands_run_without_credentials_and_output_is_reproducible(self):
        args = ["--snapshot", str(FIXTURE / "manifest.json")]
        validated = self.run_cli("validate-snapshot", *args)
        self.assertEqual(validated.returncode, 0, validated.stderr)
        self.assertTrue(json.loads(validated.stdout)["valid"])
        first = self.run_cli("recommend-offline", *args, "--viewer-id", "1")
        second = self.run_cli("recommend-offline", *args, "--viewer-id", "1")
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(first.stdout, second.stdout)

    def test_missing_snapshot_fails_without_traceback(self):
        for args in [("validate-snapshot",), ("validate-snapshot", "--snapshot", "/missing/inpose-snapshot.json")]:
            result = self.run_cli(*args)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, "")
            self.assertNotIn("Traceback", result.stderr)

    def test_import_and_help_do_not_read_artifacts_or_open_network(self):
        with patch("builtins.open", side_effect=AssertionError("unexpected read")), \
                patch.object(Path, "open", side_effect=AssertionError("unexpected artifact read")), \
                patch.object(socket, "socket", side_effect=AssertionError("unexpected network")), \
                redirect_stdout(io.StringIO()):
            for module in ["inpose_batch", "inpose_batch.snapshot", "inpose_batch.offline", "inpose_batch.bundle",
                           "inpose_batch.runs", "inpose_batch.registry", "inpose_batch.distribution",
                           "inpose_batch.feed_selector", "inpose_batch.export_contract", "inpose_batch.exporter", "inpose_batch.cli"]:
                importlib.reload(sys.modules[module])
            for args in [["--help"]] + [[command, "--help"] for command in (
                    "validate-snapshot", "recommend-offline", "validate-bundle", "register-bundle", "run-offline", "inspect-run",
                    "export-fixture", "build-preference", "select-feeds")]:
                with self.assertRaises(SystemExit) as caught:
                    main(args)
                self.assertEqual(caught.exception.code, 0)


if __name__ == "__main__":
    unittest.main()
