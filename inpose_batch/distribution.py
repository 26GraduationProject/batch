"""Full nonzero preference artifacts, separate from final candidate selection."""

import math

from .common import checksum, fields, identifier, integer, name, read_json, require


def validate_preference(value):
    fields(value, "schemaVersion kind userId clusterVersion k inputSnapshotSha256 status source sourceCount confidence missingReason coordinates", "preference")
    require(value["schemaVersion"] == "local-preference-v1" and value["kind"] == "p", "expected preference p artifact")
    identifier(value["userId"], "preference.userId")
    name(value["clusterVersion"], "preference.clusterVersion")
    integer(value["k"], "preference.k", 1)
    require(value["k"] <= 10_000, "preference.k exceeds local limit")
    checksum(value["inputSnapshotSha256"], "preference.inputSnapshotSha256")
    name(value["source"], "preference.source")
    integer(value["sourceCount"], "preference.sourceCount")
    confidence = value["confidence"]
    require(type(confidence) in (int, float) and 0 <= confidence <= 1, "confidence must be finite and in [0,1]")
    require(value["status"] in ("ready", "missing"), "invalid preference status")
    coordinates = value["coordinates"]
    require(isinstance(coordinates, list), "coordinates must be an array")
    require(len(coordinates) <= value["k"], "too many preference coordinates")
    if value["status"] == "missing":
        require(not coordinates, "missing preference must not contain coordinates")
        name(value["missingReason"], "missingReason")
        require(confidence == 0, "missing preference confidence must be zero")
    else:
        require(bool(coordinates) and value["missingReason"] is None, "ready preference requires coordinates and no missingReason")
    seen = set()
    for coordinate in coordinates:
        fields(coordinate, "clusterId weight", "coordinate")
        cid, weight = coordinate["clusterId"], coordinate["weight"]
        integer(cid, "clusterId")
        require(cid < value["k"] and cid not in seen, "duplicate/out-of-range clusterId")
        seen.add(cid)
        require(type(weight) in (int, float) and 0 < weight <= 1, "weights must be finite, positive nonzero coordinates")
    if value["status"] == "ready":
        require(abs(math.fsum(c["weight"] for c in coordinates) - 1) <= 1e-6, "preference weight sum must be 1")
    return value


def load_preference(path):
    value, sha = read_json(path)
    return validate_preference(value), sha


class UniformPreferenceScorer:
    """Synthetic smoke scorer, not a learned or behavioral preference model."""

    def score(self, snapshot, viewer_id):
        identifier(viewer_id, "viewerId")
        require(any(v["userId"] == viewer_id for v in snapshot.viewers), "viewer absent from snapshot; eligibility context required")
        k = snapshot.manifest["k"]
        return validate_preference({
            "schemaVersion": "local-preference-v1", "kind": "p", "userId": viewer_id,
            "clusterVersion": snapshot.manifest["clusterVersion"], "k": k,
            "inputSnapshotSha256": snapshot.manifest_sha256,
            "status": "ready", "source": "uniform-rule", "sourceCount": 0,
            "confidence": 0, "missingReason": None,
            "coordinates": [{"clusterId": c, "weight": 1 / k} for c in range(k)],
        })
