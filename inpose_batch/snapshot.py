"""Bounded local synthetic snapshot reader. No database or model adapters."""

from dataclasses import dataclass
from pathlib import Path

from .common import checksum, digest, fields, identifier, integer, local_file, name, parse_json, read_bytes, require, timestamp
from .export_contract import validate_extraction

SCHEMA_VERSION = "synthetic-snapshot-v1"
MAX_ROWS = 100_000


@dataclass(frozen=True)
class Snapshot:
    manifest: dict
    manifest_sha256: str
    feeds: list
    viewers: list
    files: dict

    def summary(self):
        return {
            "snapshotId": self.manifest["snapshotId"],
            "manifestSha256": self.manifest_sha256,
            "kind": self.manifest["kind"],
            "clusterVersion": self.manifest["clusterVersion"],
            "k": self.manifest["k"],
            "cutoff": self.manifest["cutoff"],
            "sources": {
                key: {field: source[field] for field in (
                    "rowCount", "sha256", "completeThrough", "watermarkMethod"
                )} for key, source in self.manifest["sources"].items()
            },
        }


def _ids(values, label):
    require(isinstance(values, list), f"{label}: expected array")
    for value in values:
        identifier(value, label)
    require(len(values) == len(set(values)), f"{label}: duplicate ID")


def load_snapshot(path):
    """Validate all inputs before returning any candidate rows.

    Freshness is recorded, not evaluated against the wall clock: old snapshots
    remain useful for offline replay. This does not authorize publication.
    """
    path = Path(path)
    raw = read_bytes(path)
    manifest, manifest_hash = parse_json(raw, str(path)), digest(raw)
    files = {path.name: raw}
    require(isinstance(manifest, dict), "manifest: expected object")
    version = manifest.get("schemaVersion")
    require(version in (SCHEMA_VERSION, "synthetic-snapshot-v2", "cache-replay-snapshot-v1"), "unsupported snapshot schemaVersion")
    fields(manifest, "schemaVersion snapshotId kind clusterVersion k cutoff createdAt sources" +
           (" extraction" if version == "synthetic-snapshot-v2" else ""), "manifest")
    replay = version == "cache-replay-snapshot-v1"
    require(manifest["kind"] == ("cache-replay" if replay else "synthetic"), "snapshot kind/version mismatch")
    name(manifest["snapshotId"], "snapshotId")
    name(manifest["clusterVersion"], "clusterVersion")
    integer(manifest["k"], "k", 1)
    require(manifest["k"] <= 10_000, "k exceeds local limit 10000")
    cutoff = timestamp(manifest["cutoff"], "cutoff")
    created = timestamp(manifest["createdAt"], "createdAt")
    require(cutoff <= created, "cutoff must not follow createdAt")
    fields(manifest["sources"], "feeds viewers", "sources")
    loaded, paths = {}, set()
    for key, source in manifest["sources"].items():
        fields(source, "path sha256 rowCount completeThrough watermarkMethod extractedAt", key)
        checksum(source["sha256"], f"{key}.sha256")
        integer(source["rowCount"], f"{key}.rowCount")
        require(source["rowCount"] <= MAX_ROWS, f"{key}: exceeds local row limit")
        extracted = timestamp(source["extractedAt"], f"{key}.extractedAt")
        if replay:
            require(source["completeThrough"] is None and source["watermarkMethod"] == "unverified-cache-replay",
                    "cache replay cannot claim verified watermark")
            require(cutoff <= extracted <= created, "invalid cache cutoff/extraction order")
        else:
            complete = timestamp(source["completeThrough"], f"{key}.completeThrough")
            require(complete <= cutoff <= extracted <= created, f"{key}: invalid watermark/cutoff/extraction order")
            require(source["watermarkMethod"] == "synthetic-fixture-v1", f"{key}: unsupported watermark method")
        target = local_file(path.parent, source["path"])
        require(target not in paths and target != path.resolve(), f"{key}: reused source path")
        paths.add(target)
        raw = read_bytes(target)
        rows, actual_hash = parse_json(raw, str(target)), digest(raw)
        require(actual_hash == source["sha256"], f"{key}: checksum mismatch")
        files[target.relative_to(path.parent.resolve()).as_posix()] = raw
        require(isinstance(rows, list), f"{key}: expected array")
        require(len(rows) == source["rowCount"], f"{key}: rowCount mismatch")
        loaded[key] = rows

    seen = set()
    for row in loaded["feeds"]:
        fields(row, "feedId ownerUserId clusterId feedCreatedAt assetRevision currentAssetRevision eligible", "feed")
        identifier(row["feedId"], "feedId")
        identifier(row["ownerUserId"], "ownerUserId")
        require(row["feedId"] not in seen, "duplicate feedId")
        seen.add(row["feedId"])
        integer(row["clusterId"], "clusterId")
        require(row["clusterId"] < manifest["k"], "clusterId outside declared K")
        require(timestamp(row["feedCreatedAt"], "feedCreatedAt") < cutoff, "feed at or after cutoff")
        name(row["assetRevision"], "assetRevision")
        name(row["currentAssetRevision"], "currentAssetRevision")
        require(type(row["eligible"]) is bool, "feed.eligible: expected boolean")

    seen = set()
    for row in loaded["viewers"]:
        fields(row, "userId excludedFeedIds excludedUserIds", "viewer")
        identifier(row["userId"], "userId")
        require(row["userId"] not in seen, "duplicate viewer userId")
        seen.add(row["userId"])
        _ids(row["excludedFeedIds"], "excludedFeedIds")
        _ids(row["excludedUserIds"], "excludedUserIds")
    if version == "synthetic-snapshot-v2":
        validate_extraction(manifest["extraction"], manifest)
    return Snapshot(manifest, manifest_hash, loaded["feeds"], loaded["viewers"], files)
