from concurrent.futures import ThreadPoolExecutor
import copy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from inpose_batch.bundle import load_bundle, validate_compatibility, validate_executable
from inpose_batch.common import ContractError, digest, encode_json, read_json, write_new
from inpose_batch.registry import register_bundle
from inpose_batch.runs import LocalRun, inspect_run, run_offline
from inpose_batch.snapshot import load_snapshot

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "tests/fixtures/synthetic/manifest.json"
BUNDLE = ROOT / "tests/fixtures/bundle/manifest.json"


class LocalFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        shutil.copytree(BUNDLE.parent, self.root / "bundle")
        self.path = self.root / "bundle/manifest.json"
        self.m, _ = read_json(self.path)

    def save(self):
        self.path.write_bytes(encode_json(self.m))

    def change_artifact(self, section, mutate):
        ref = self.m[section]["artifact"]
        path = self.path.parent / ref["path"]
        value, _ = read_json(path)
        mutate(value)
        raw = encode_json(value)
        path.write_bytes(raw)
        ref["sha256"] = digest(raw)
        self.save()

    def trained_contract(self):
        self.m["kind"] = "trained"
        self.m["codeCommit"] = "1" * 40
        self.m["ranker"]["kind"] = "lightgbm"
        for filename in ("weights.bin", "model.txt"):
            (self.path.parent / filename).write_bytes(b"synthetic opaque bytes; not a trained model")
        sha = digest(b"synthetic opaque bytes; not a trained model")
        self.m["encoder"]["weights"] = {"path": "weights.bin", "sha256": sha}
        self.m["featureSchema"]["version"] = "synthetic-feature-v1"
        self.change_artifact("featureSchema", lambda value: value.update(
            version="synthetic-feature-v1", features=[
                {"name": "views", "meaning": "Synthetic view count before cutoff"},
                {"name": "likes", "meaning": "Synthetic like count before cutoff"},
            ]))
        self.change_artifact("ranker", lambda value: value.update(
            kind="lightgbm", featureSchemaVersion="synthetic-feature-v1",
            featureSchemaSha256=self.m["featureSchema"]["artifact"]["sha256"],
            featureOrder=["views", "likes"], model={"path": "model.txt", "sha256": sha}))


class BundleTests(LocalFixture):
    def test_fixture_and_source_freshness_deadline(self):
        bundle = load_bundle(self.path)
        compatibility = validate_compatibility(bundle, load_snapshot(SNAPSHOT))
        self.assertEqual(compatibility["inputFreshUntil"], "2026-11-08T00:00:00+00:00")
        self.assertFalse(compatibility["freshnessEnforced"])
        self.assertFalse(bundle.summary()["inferenceVerified"])
        validate_executable(bundle)

    def test_cluster_dimension_k_version_and_encoder_are_bound(self):
        original = self.path.parent.joinpath("centroids.json").read_bytes()
        for key, value in [("k", 500), ("dimension", 3), ("clusterVersion", "other-v1"),
                           ("preprocessVersion", "other-v1"), ("values", [[1, 0]]),
                           ("values", [[1], [0], [-1]])]:
            with self.subTest(key=key, value=value):
                self.path.parent.joinpath("centroids.json").write_bytes(original)
                self.change_artifact("cluster", lambda obj: obj.update({key: value}))
                with self.assertRaises(ContractError):
                    load_bundle(self.path)

    def test_nonfinite_centroids_rejected_even_when_valid_json_number_overflows(self):
        path = self.path.parent / "centroids.json"
        raw = path.read_bytes().replace(b"1,", b"1e999,", 1)
        path.write_bytes(raw)
        self.m["cluster"]["artifact"]["sha256"] = digest(raw)
        self.save()
        with self.assertRaisesRegex(ContractError, "non-finite"):
            load_bundle(self.path)

    def test_hash_and_path_escape_rejected(self):
        original = copy.deepcopy(self.m)
        for path, sha in [("../outside.json", "0" * 64), ("/tmp/centroids.json", "0" * 64),
                           ("centroids.json", "0" * 64)]:
            self.m = copy.deepcopy(original)
            self.m["cluster"]["artifact"].update(path=path, sha256=sha)
            self.save()
            with self.assertRaises(ContractError):
                load_bundle(self.path)

    def test_extremely_large_integer_centroid_is_a_contract_error(self):
        self.change_artifact("cluster", lambda value: value["values"][0].__setitem__(0, 10 ** 400))
        with self.assertRaisesRegex(ContractError, "non-finite"):
            load_bundle(self.path)

    def test_schema_and_policy_mismatch_rejected(self):
        original = copy.deepcopy(self.m)
        for key, value in [("servingPolicyVersion", "unsupported-v1"), ("schemaVersion", "unknown"),
                           ("surface", "profile"), ("kind", "unknown"),
                           ("distributionFormat", "top50-only"), ("bundleId", "REQUIRED"),
                           ("codeCommit", "REQUIRED")]:
            with self.subTest(key=key):
                self.m = copy.deepcopy(original)
                self.m[key] = value
                self.save()
                with self.assertRaises(ContractError):
                    load_bundle(self.path)

    def test_snapshot_k500_k1000_mix_is_rejected(self):
        bundle = load_bundle(self.path)
        snapshot = load_snapshot(SNAPSHOT)
        bundle.manifest["cluster"]["k"] = 500
        snapshot.manifest["k"] = 1000
        with self.assertRaisesRegex(ContractError, "K mismatch"):
            validate_compatibility(bundle, snapshot)

    def test_required_sources_and_lags_are_checked(self):
        self.m["inputContract"]["maxInputLagSecondsBySource"]["feeds"] = True
        self.save()
        with self.assertRaises(ContractError):
            load_bundle(self.path)
        self.m["inputContract"] = {"requiredSources": ["events"], "maxInputLagSecondsBySource": {"events": 60}}
        self.save()
        with self.assertRaisesRegex(ContractError, "missing required source"):
            validate_compatibility(load_bundle(self.path), load_snapshot(SNAPSHOT))

    def test_trained_metadata_validation_never_implies_executable_model(self):
        self.trained_contract()
        bundle = load_bundle(self.path)
        self.assertFalse(bundle.summary()["inferenceVerified"])
        with self.assertRaisesRegex(ContractError, "inference is not implemented"):
            validate_executable(bundle)

    def test_feature_order_mismatch_is_rejected(self):
        self.trained_contract()
        self.change_artifact("ranker", lambda value: value.update(featureOrder=["likes", "views"]))
        with self.assertRaisesRegex(ContractError, "featureOrder"):
            load_bundle(self.path)

    def test_same_shape_different_feature_meaning_is_not_compatible(self):
        self.trained_contract()
        self.change_artifact("featureSchema", lambda value: value["features"][0].update(meaning="Decayed view count"))
        with self.assertRaisesRegex(ContractError, "featureSchemaSha256"):
            load_bundle(self.path)

    def test_feature_semantic_version_must_match_ranker(self):
        self.trained_contract()
        self.m["featureSchema"]["version"] = "synthetic-feature-v2"
        self.change_artifact("featureSchema", lambda value: value.update(version="synthetic-feature-v2"))
        with self.assertRaisesRegex(ContractError, "featureSchemaVersion"):
            load_bundle(self.path)

    def test_trained_model_bytes_are_hashed(self):
        self.trained_contract()
        (self.path.parent / "model.txt").write_bytes(b"changed")
        with self.assertRaisesRegex(ContractError, "ranker.model: checksum"):
            load_bundle(self.path)


class RegistryTests(LocalFixture):
    def register(self):
        return register_bundle(self.path, self.root / "registry")

    def test_registration_is_idempotent_and_inputs_are_archived(self):
        first, second = self.register(), self.register()
        self.assertFalse(first["reused"])
        self.assertTrue(second["reused"])
        shutil.rmtree(self.path.parent)
        self.assertEqual(load_bundle(first["manifestPath"]).manifest_sha256, first["manifestSha256"])

    def test_reusing_bundle_id_for_different_manifest_fails(self):
        first = self.register()
        self.m["policyVersion"] = "uniform-v2"
        self.save()
        with self.assertRaisesRegex(ContractError, "bundleId already registered"):
            self.register()
        self.assertEqual(load_bundle(first["manifestPath"]).manifest_sha256, first["manifestSha256"])

    def test_feature_version_cannot_be_reused_even_with_changed_model_contract(self):
        self.trained_contract()
        self.register()
        self.m["bundleId"] = "second-model"
        self.change_artifact("featureSchema", lambda value: value["features"][0].update(meaning="Decayed views"))
        self.change_artifact("ranker", lambda value: value.update(featureSchemaSha256=self.m["featureSchema"]["artifact"]["sha256"]))
        load_bundle(self.path)  # Internally consistent declarations; registry must reject version reuse.
        with self.assertRaisesRegex(ContractError, "bump the version"):
            self.register()

    def test_concurrent_same_bundle_registration_has_one_winner(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: self.register(), range(4)))
        self.assertEqual(sum(not r["reused"] for r in results), 1)
        self.assertFalse(list((self.root / "registry/bundles").glob(".pending-*")))

    def test_manifest_filename_change_keeps_same_registered_identity(self):
        first = self.register()
        renamed = self.path.with_name("renamed.json")
        self.path.rename(renamed)
        second = register_bundle(renamed, self.root / "registry")
        self.assertTrue(second["reused"])
        self.assertEqual(first["manifestPath"], second["manifestPath"])

    def test_registry_symlink_cannot_redirect_writes_outside_root(self):
        registry = self.root / "registry"
        registry.mkdir()
        outside = self.root / "outside"
        outside.mkdir()
        (registry / "bundles").symlink_to(outside)
        with self.assertRaisesRegex(ContractError, "escapes root"):
            self.register()
        self.assertEqual(list(outside.iterdir()), [])


class RunTests(LocalFixture):
    def run_local(self, run_id="test-run", **overrides):
        args = dict(snapshot_path=SNAPSHOT, bundle_path=self.path, viewer_id="1", limit=8,
                    runs_dir=self.root / "runs", dependency_lock=ROOT / "requirements.lock", run_id=run_id)
        args.update(overrides)
        return run_offline(**args)

    def test_complete_run_has_replayable_inputs_and_verified_output(self):
        record = self.run_local()
        run_path = Path(record["runPath"])
        self.assertEqual(record["status"], "completed")
        self.assertEqual(record["metrics"], {"selectedCount": 6, "shortfall": 2, "searchedRows": 12})
        self.assertEqual(inspect_run(self.root / "runs", "test-run")["status"], "completed")
        self.assertEqual(load_snapshot(run_path / "inputs/snapshot/manifest.json").manifest_sha256, load_snapshot(SNAPSHOT).manifest_sha256)
        self.assertEqual(load_bundle(run_path / "inputs/bundle/manifest.json").manifest_sha256, load_bundle(self.path).manifest_sha256)
        self.assertTrue((run_path / "code/inpose_batch/runs.py").is_file())
        self.assertTrue((run_path / "environment/requirements.lock").is_file())

    def test_rerun_uses_new_id_and_has_same_result_checksum(self):
        first, second = self.run_local("run-a"), self.run_local("run-b")
        self.assertEqual(first["artifacts"]["result.json"], second["artifacts"]["result.json"])
        terminal = (Path(first["runPath"]) / "terminal.json").read_bytes()
        with self.assertRaisesRegex(ContractError, "already exists"):
            self.run_local("run-a")
        self.assertEqual((Path(first["runPath"]) / "terminal.json").read_bytes(), terminal)

    def test_invalid_input_failure_is_persisted(self):
        with self.assertRaisesRegex(ContractError, "failed"):
            self.run_local(snapshot_path=self.root / "missing.json")
        record = inspect_run(self.root / "runs", "test-run")
        self.assertEqual(record["status"], "failed")
        self.assertEqual(record["error"]["type"], "FileNotFoundError")
        self.assertNotIn("result.json", record["artifacts"])

    def test_internal_failure_and_interrupt_are_persisted(self):
        for idx, error in enumerate([RuntimeError("injected failure"), KeyboardInterrupt()]):
            with self.subTest(error=type(error).__name__), patch("inpose_batch.runs.recommend", side_effect=error):
                with self.assertRaises(type(error)):
                    self.run_local(f"error-{idx}")
                record = inspect_run(self.root / "runs", f"error-{idx}")
                self.assertEqual(record["status"], "failed")
                self.assertEqual(record["error"]["type"], type(error).__name__)

    def test_partial_result_write_never_becomes_success(self):
        from inpose_batch import runs
        original = runs.write_new

        def fail_result(path, raw):
            if Path(path).name == "result.json":
                raise OSError("injected write failure")
            return original(path, raw)

        with patch("inpose_batch.runs.write_new", side_effect=fail_result):
            with self.assertRaisesRegex(ContractError, "write failure"):
                self.run_local()
        self.assertEqual(inspect_run(self.root / "runs", "test-run")["status"], "failed")

    def test_failed_terminal_commit_can_only_record_failure(self):
        from inpose_batch import runs
        original = runs.write_new

        def fail_completion(path, raw):
            if Path(path).name == "terminal.json" and json.loads(raw)["status"] == "completed":
                raise OSError("injected terminal write failure")
            return original(path, raw)

        with patch("inpose_batch.runs.write_new", side_effect=fail_completion):
            with self.assertRaisesRegex(ContractError, "terminal write failure"):
                self.run_local()
        self.assertEqual(inspect_run(self.root / "runs", "test-run")["status"], "failed")

    def test_finished_run_cannot_be_mutated_or_reclassified(self):
        for status in ["completed", "failed"]:
            run = LocalRun(self.root / "runs", status, {})
            run.write("result.json", b"{}")
            run.finish(status, error={"type": "test"} if status == "failed" else None)
            for operation in [lambda: run.write("more.json", b"{}"), lambda: run.finish("failed", error={})]:
                with self.assertRaisesRegex(ContractError, "terminal record"):
                    operation()

    def test_concurrent_same_run_id_does_not_overwrite(self):
        def attempt(_):
            try:
                return self.run_local()["status"]
            except ContractError:
                return "rejected"
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(attempt, range(4)))
        self.assertEqual(results.count("completed"), 1)
        self.assertEqual(results.count("rejected"), 3)

    def test_artifact_corruption_is_detected_on_inspection(self):
        record = self.run_local()
        (Path(record["runPath"]) / "result.json").write_bytes(b"changed")
        with self.assertRaisesRegex(ContractError, "checksum mismatch"):
            inspect_run(self.root / "runs", "test-run")

    def test_unfinished_run_is_not_reported_as_completed(self):
        LocalRun(self.root / "runs", "interrupted", {})
        self.assertEqual(inspect_run(self.root / "runs", "interrupted")["status"], "incomplete")

    def test_run_does_not_modify_external_inputs_or_head(self):
        head = self.root / "head.json"
        head.write_text('{"generationId":"unchanged"}')
        before = {p: p.read_bytes() for p in self.path.parent.iterdir()}
        self.run_local()
        self.assertEqual(head.read_text(), '{"generationId":"unchanged"}')
        self.assertEqual(before, {p: p.read_bytes() for p in self.path.parent.iterdir()})

    def test_atomic_file_writer_preserves_existing_bytes(self):
        target = self.root / "atomic.json"
        write_new(target, b"first")
        with self.assertRaises(FileExistsError):
            write_new(target, b"second")
        self.assertEqual(target.read_bytes(), b"first")
        self.assertEqual(list(self.root.glob(".pending-*")), [])

    def test_cli_validation_recording_and_inspection(self):
        commands = [
            ["validate-bundle", "--bundle", str(self.path), "--snapshot", str(SNAPSHOT)],
            ["register-bundle", "--bundle", str(self.path), "--registry-dir", str(self.root / "registry")],
            ["run-offline", "--bundle", str(self.path), "--snapshot", str(SNAPSHOT), "--viewer-id", "1",
             "--runs-dir", str(self.root / "runs"), "--dependency-lock", str(ROOT / "requirements.lock"), "--run-id", "cli-run"],
            ["inspect-run", "--runs-dir", str(self.root / "runs"), "--run-id", "cli-run"],
        ]
        for args in commands:
            result = subprocess.run([sys.executable, "-m", "inpose_batch", *args], cwd=ROOT, env={}, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIsInstance(json.loads(result.stdout), dict)


if __name__ == "__main__":
    unittest.main()
