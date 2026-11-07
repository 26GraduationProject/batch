"""Append-only local runs. Terminal records are committed after artifacts."""

from pathlib import Path
import platform
import uuid

from . import __version__
from .bundle import load_bundle, validate_compatibility, validate_executable
from .common import ContractError, digest, encode_json, fields, local_file, name, read_bytes, read_json, require, utcnow, write_new
from .offline import recommend
from .snapshot import load_snapshot


class LocalRun:
    def __init__(self, root, run_id, request):
        name(run_id, "runId")
        root = Path(root).resolve()
        root.mkdir(parents=True, exist_ok=True)
        self.path = root / run_id
        try:
            self.path.mkdir()
        except FileExistsError as exc:
            raise ContractError(f"runId already exists: {run_id}; rerun with a new ID") from exc
        self.run_id = run_id
        self.artifacts = {}
        self.write("started.json", encode_json({
            "schemaVersion": "local-run-v1", "runId": run_id, "status": "running",
            "startedAt": utcnow(), "request": request,
        }))

    def _check_open(self):
        require(not (self.path / "terminal.json").exists(), "run already has a terminal record")

    def write(self, relative, raw):
        self._check_open()
        target = local_file(self.path, relative)
        require(target != self.path / "terminal.json", "terminal record is reserved")
        write_new(target, raw)
        self.artifacts[target.relative_to(self.path).as_posix()] = digest(raw)

    def archive(self, prefix, files):
        for relative, raw in files.items():
            self.write(f"{prefix}/{relative}", raw)

    def finish(self, status, *, metrics=None, error=None):
        self._check_open()
        require(status in ("completed", "failed"), "invalid terminal status")
        require((status == "completed" and error is None and "result.json" in self.artifacts)
                or (status == "failed" and error is not None), "terminal payload/status mismatch")
        # Verify all published files before allowing a successful terminal record.
        if status == "completed":
            for relative, expected in self.artifacts.items():
                require(digest(read_bytes(local_file(self.path, relative))) == expected,
                        f"run artifact changed before completion: {relative}")
        record = {
            "schemaVersion": "local-run-v1", "runId": self.run_id, "status": status,
            "finishedAt": utcnow(), "artifacts": dict(self.artifacts),
            "metrics": metrics, "error": error,
        }
        write_new(self.path / "terminal.json", encode_json(record))
        return {"runPath": str(self.path), **record}


def _provenance(run, dependency_lock):
    code_files = {p.name: p.read_bytes() for p in sorted(Path(__file__).parent.glob("*.py"))}
    run.archive("code/inpose_batch", code_files)
    code_hashes = {key: digest(raw) for key, raw in code_files.items()}
    lock = read_bytes(dependency_lock)
    run.write("environment/requirements.lock", lock)
    return {
        "packageVersion": __version__, "batchCodeSha256": digest(encode_json(code_hashes)),
        "batchSourceFiles": code_hashes, "backendCodeVersion": None,
        "dependencyLockSha256": digest(lock),
        "python": platform.python_version(), "implementation": platform.python_implementation(),
        "platform": platform.platform(), "machine": platform.machine(),
        "seed": None, "randomness": "none",
        "evaluationDefinition": "structural-smoke-v1", "qualityMetricsAvailable": False,
    }


def run_offline(*, snapshot_path, bundle_path, viewer_id, limit, runs_dir, dependency_lock, run_id=None):
    run = LocalRun(runs_dir, run_id or str(uuid.uuid4()), {
        "snapshotPath": str(Path(snapshot_path).resolve()), "bundlePath": str(Path(bundle_path).resolve()),
        "viewerId": viewer_id, "limit": limit, "dependencyLockPath": str(Path(dependency_lock).resolve()),
    })
    try:
        run.write("provenance.json", encode_json(_provenance(run, dependency_lock)))
        snapshot = load_snapshot(snapshot_path)
        run.archive("inputs/snapshot", snapshot.files)
        bundle = load_bundle(bundle_path)
        run.archive("inputs/bundle", bundle.files)
        compatibility = validate_compatibility(bundle, snapshot)
        validate_executable(bundle)
        result = recommend(snapshot, viewer_id, limit)
        result["bundle"] = bundle.summary()
        result["compatibility"] = compatibility
        run.write("result.json", encode_json(result))
        metrics = {
            "selectedCount": len(result["items"]), "shortfall": result["selection"]["shortfall"],
            "searchedRows": result["selection"]["searchedRows"],
        }
        return run.finish("completed", metrics=metrics)
    except (Exception, KeyboardInterrupt) as exc:
        # A terminal commit that already succeeded must never be replaced.
        if not (run.path / "terminal.json").exists():
            run.finish("failed", error={"type": type(exc).__name__, "message": str(exc)})
        if isinstance(exc, (ContractError, OSError)):
            raise ContractError(f"run {run.run_id} failed ({run.path}): {exc}") from exc
        raise


def inspect_run(runs_dir, run_id):
    name(run_id, "runId")
    root = Path(runs_dir).resolve()
    path = local_file(root, run_id)
    started, _ = read_json(local_file(path, "started.json"))
    require(isinstance(started, dict) and started.get("runId") == run_id and started.get("schemaVersion") == "local-run-v1", "invalid run identity")
    terminal = local_file(path, "terminal.json")
    if not terminal.exists():
        return {"runId": run_id, "runPath": str(path), "status": "incomplete", "started": started}
    record, _ = read_json(terminal)
    fields(record, "schemaVersion runId status finishedAt artifacts metrics error", "terminal record")
    require(record["schemaVersion"] == "local-run-v1" and record["runId"] == run_id, "invalid terminal identity")
    require(record["status"] in ("completed", "failed"), "invalid terminal status")
    require(isinstance(record["artifacts"], dict), "invalid artifact index")
    for relative, expected in record["artifacts"].items():
        require(digest(read_bytes(local_file(path, relative))) == expected, f"run artifact checksum mismatch: {relative}")
    require("started.json" in record["artifacts"], "missing started record")
    if record["status"] == "completed":
        require("result.json" in record["artifacts"] and record["error"] is None, "incomplete completed run")
    return {"runPath": str(path), **record}
