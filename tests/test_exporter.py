from dataclasses import replace
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from inpose_batch.common import ContractError, encode_json, read_json, timestamp
from inpose_batch.export_contract import ExportLimits
from inpose_batch.exporter import FrozenFixtureSource, SourcePage, collect_source, export_snapshot
from inpose_batch.snapshot import load_snapshot

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "tests/fixtures/source/normalized.json"
START = "2026-11-01T00:00:00Z"
CUTOFF = "2026-11-07T00:00:00Z"


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / "source.json"
        self.path.write_bytes(SOURCE.read_bytes())
        self.adapter = FrozenFixtureSource(self.path)

    def export(self, **kwargs):
        options = dict(output_dir=self.root / "out", snapshot_id="export-test-v1", cluster_version="synthetic-k3-v1",
                       k=3, window_start=START, cutoff=CUTOFF, limits=ExportLimits(page_size=2),
                       created_at="2026-11-07T00:05:00Z")
        options.update(kwargs)
        return export_snapshot(self.adapter, **options)

    def change_source(self, mutate):
        value, _ = read_json(self.path)
        mutate(value)
        self.path.write_bytes(encode_json(value))
        self.adapter = FrozenFixtureSource(self.path)

    def test_keyset_pages_with_timestamp_ties_and_nonmonotonic_primary_keys(self):
        result = self.export()
        snapshot = load_snapshot(result["manifestPath"])
        self.assertEqual(len(snapshot.feeds), 12)
        self.assertEqual(len({r["feedId"] for r in snapshot.feeds}), 12)
        self.assertEqual(snapshot.feeds[0]["feedId"], "110")
        self.assertEqual(snapshot.feeds[-1]["feedId"], "107")
        self.assertEqual(result["extraction"]["sources"]["feeds"]["pages"], 6)
        self.assertEqual(snapshot.manifest["schemaVersion"], "synthetic-snapshot-v2")
        self.assertEqual(snapshot.manifest["sources"]["feeds"]["completeThrough"], "2026-11-05T00:00:00Z")

    def test_late_commit_is_excluded_then_found_by_a_new_overlapping_view(self):
        first = load_snapshot(self.export()["manifestPath"])
        self.assertNotIn("113", {r["feedId"] for r in first.feeds})
        self.assertNotIn("114", {r["feedId"] for r in first.feeds})  # Exact cutoff is excluded.
        self.change_source(lambda value: value.update(readAt="2026-11-09T00:00:00Z", consistencyToken="later-view"))
        second = load_snapshot(self.export(output_dir=self.root / "later", cutoff="2026-11-09T00:00:00Z",
                                           created_at="2026-11-09T00:00:00Z")["manifestPath"])
        self.assertIn("113", {r["feedId"] for r in second.feeds})
        self.assertIn("114", {r["feedId"] for r in second.feeds})

    def test_empty_healthy_source_and_stalled_watermark_remain_distinct(self):
        self.change_source(lambda value: value["sources"]["feeds"].update(rows=[], completeThrough=CUTOFF))
        healthy = load_snapshot(self.export()["manifestPath"])
        self.change_source(lambda value: value["sources"]["feeds"].update(completeThrough="2026-11-02T00:00:00Z"))
        stalled = load_snapshot(self.export(output_dir=self.root / "stalled")["manifestPath"])
        self.assertEqual(healthy.feeds, stalled.feeds)
        self.assertNotEqual(healthy.manifest["sources"]["feeds"]["completeThrough"],
                            stalled.manifest["sources"]["feeds"]["completeThrough"])

    def test_watermark_cannot_claim_uncommitted_rows_are_complete(self):
        with self.assertRaisesRegex(ContractError, "uncommitted"):
            self.change_source(lambda value: value["sources"]["feeds"].update(completeThrough=CUTOFF))

    def test_null_duplicate_and_missing_watermark_are_rejected(self):
        original = self.path.read_bytes()
        changes = [lambda v: v["sources"]["feeds"]["rows"][0].update(rowId=None),
                   lambda v: v["sources"]["feeds"]["rows"].append(v["sources"]["feeds"]["rows"][0]),
                   lambda v: v["sources"]["feeds"].pop("completeThrough")]
        for mutate in changes:
            with self.subTest(change=mutate):
                self.path.write_bytes(original)
                with self.assertRaises(ContractError):
                    self.change_source(mutate)

    def test_source_and_output_are_never_overwritten(self):
        source_bytes = self.path.read_bytes()
        self.export()
        manifest_bytes = (self.root / "out/manifest.json").read_bytes()
        with self.assertRaisesRegex(ContractError, "already exists"):
            self.export()
        self.assertEqual(source_bytes, self.path.read_bytes())
        self.assertEqual(manifest_bytes, (self.root / "out/manifest.json").read_bytes())

    def test_row_and_request_exhaustion_never_publish_partial_snapshot(self):
        for key, limits in [("rows", ExportLimits(page_size=2, max_rows=3)),
                            ("requests", ExportLimits(page_size=2, max_requests=1))]:
            with self.subTest(key=key):
                output = self.root / key
                with self.assertRaisesRegex(ContractError, "budget exhausted"):
                    self.export(output_dir=output, limits=limits)
                self.assertFalse((output / "manifest.json").exists())
                self.assertTrue((output / ".export-failed.json").exists())

    def test_timeout_retries_same_cursor_and_is_bounded(self):
        original = self.adapter.fetch_page
        calls = []

        def once(source, **kwargs):
            calls.append(kwargs["after"])
            if len(calls) == 1:
                raise TimeoutError("temporary")
            return original(source, **kwargs)

        with patch.object(self.adapter, "fetch_page", side_effect=once):
            result = self.export()
        self.assertEqual(calls[:2], [None, None])
        self.assertEqual(result["extraction"]["sources"]["feeds"]["retries"], 1)
        with patch.object(self.adapter, "fetch_page", side_effect=TimeoutError) as fetch:
            with self.assertRaisesRegex(ContractError, "retry budget"):
                self.export(output_dir=self.root / "timeouts")
            self.assertEqual(fetch.call_count, 3)

    def test_remaining_row_budget_reduces_request_limit_before_reading(self):
        original = self.adapter.fetch_page
        requested = []

        def observe(source, **kwargs):
            requested.append(kwargs["limit"])
            return original(source, **kwargs)

        with patch.object(self.adapter, "fetch_page", side_effect=observe):
            with self.assertRaisesRegex(ContractError, "row budget"):
                self.export(limits=ExportLimits(page_size=2, max_rows=3))
        self.assertEqual(requested, [2, 1])

    def test_record_outside_frozen_read_view_is_rejected(self):
        original = self.adapter.fetch_page

        def future_commit(source, **kwargs):
            page = original(source, **kwargs)
            changed = {**page.rows[0], "committedAt": "2026-11-08T00:00:00Z"}
            return replace(page, rows=(changed, *page.rows[1:]))

        with patch.object(self.adapter, "fetch_page", side_effect=future_commit):
            with self.assertRaisesRegex(ContractError, "outside frozen window"):
                self.export()

    def test_source_metadata_change_during_export_is_rejected(self):
        original = self.adapter.fetch_page

        def change_metadata(source, **kwargs):
            page = original(source, **kwargs)
            self.adapter.complete_through["feeds"] = "2026-11-01T00:00:00Z"
            return page

        with patch.object(self.adapter, "fetch_page", side_effect=change_metadata):
            with self.assertRaisesRegex(ContractError, "source view changed"):
                self.export()

    def test_changed_token_oversized_page_and_empty_nonterminal_page_fail(self):
        original = self.adapter.fetch_page
        for mode in ("token", "size", "empty"):
            def invalid(source, **kwargs):
                page = original(source, **kwargs)
                if mode == "token":
                    return replace(page, consistency_token="different-view")
                if mode == "size":
                    return replace(page, rows=page.rows * 2)
                return replace(page, rows=(), exhausted=False)
            with self.subTest(mode=mode), patch.object(self.adapter, "fetch_page", side_effect=invalid):
                with self.assertRaises(ContractError):
                    self.export(output_dir=self.root / mode)
                self.assertFalse((self.root / mode / "manifest.json").exists())

    def test_nonadvancing_cursor_is_rejected(self):
        page = self.adapter.fetch_page("feeds", window_start=timestamp(START, "start"), cutoff=timestamp(CUTOFF, "cutoff"),
                                       after=None, limit=2, timeout_seconds=5)
        with patch.object(self.adapter, "fetch_page", return_value=page):
            with self.assertRaisesRegex(ContractError, "cursor did not advance"):
                self.export()

    def test_duration_and_driver_deadlines_are_checked(self):
        fake_clock = iter([0, 0, 0, 2, 2])
        with self.assertRaisesRegex(ContractError, "retry budget"):
            collect_source(self.adapter, "feeds", window_start=timestamp(START, "start"), cutoff=timestamp(CUTOFF, "cutoff"),
                           limits=ExportLimits(request_timeout_seconds=1, max_retries=0), clock=lambda: next(fake_clock))
        fake_clock = iter([0, 61])
        with self.assertRaisesRegex(ContractError, "duration budget"):
            collect_source(self.adapter, "feeds", window_start=timestamp(START, "start"), cutoff=timestamp(CUTOFF, "cutoff"),
                           limits=ExportLimits(), clock=lambda: next(fake_clock))

    def test_malformed_normalized_payload_is_not_published(self):
        self.change_source(lambda value: value["sources"]["feeds"]["rows"][0]["value"].update(clusterId=999))
        with self.assertRaisesRegex(ContractError, "clusterId"):
            self.export()
        self.assertFalse((self.root / "out/manifest.json").exists())

    def test_extraction_metadata_corruption_is_rejected_by_reader(self):
        result = self.export()
        manifest, _ = read_json(result["manifestPath"])
        manifest["extraction"]["sources"]["feeds"]["exhausted"] = False
        Path(result["manifestPath"]).write_bytes(encode_json(manifest))
        with self.assertRaisesRegex(ContractError, "partial extraction"):
            load_snapshot(result["manifestPath"])

    def test_cli_export_build_select_and_run_pipeline(self):
        out = self.root / "cli-out"
        preference = self.root / "p.json"
        selected = self.root / "selected.json"
        commands = [
            ["export-fixture", "--source", str(self.path), "--output-dir", str(out), "--snapshot-id", "cli-export",
             "--cluster-version", "synthetic-k3-v1", "--k", "3", "--window-start", START, "--cutoff", CUTOFF, "--page-size", "2"],
            ["build-preference", "--snapshot", str(out / "manifest.json"), "--viewer-id", "1", "--output", str(preference)],
            ["select-feeds", "--snapshot", str(out / "manifest.json"), "--preference", str(preference), "--limit", "8", "--output", str(selected)],
            ["run-offline", "--snapshot", str(out / "manifest.json"), "--bundle", str(ROOT / "tests/fixtures/bundle/manifest.json"),
             "--viewer-id", "1", "--runs-dir", str(self.root / "runs"), "--run-id", "exported-snapshot-run",
             "--dependency-lock", str(ROOT / "requirements.lock")],
        ]
        for args in commands:
            completed = subprocess.run([sys.executable, "-m", "inpose_batch", *args], cwd=ROOT, env={}, capture_output=True, text=True)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertIsInstance(json.loads(completed.stdout), dict)
        result, _ = read_json(selected)
        self.assertEqual([item["targetId"] for item in result["items"]], ["101", "104", "102", "105", "112", "110"])


if __name__ == "__main__":
    unittest.main()
