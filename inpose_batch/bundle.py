"""Local artifact and declared compatibility checks, without model execution."""

from dataclasses import dataclass
from datetime import timedelta
import math
from pathlib import Path
import re
import sys

from .common import ContractError, checksum, digest, fields, identifier, integer, local_file, name, parse_json, read_bytes, require, timestamp
from .offline import POLICY_VERSION


@dataclass(frozen=True)
class Bundle:
    manifest: dict
    manifest_sha256: str
    files: dict

    def summary(self):
        m = self.manifest
        return {
            "bundleId": m["bundleId"], "manifestSha256": self.manifest_sha256,
            "kind": m["kind"], "surface": m["surface"],
            "clusterVersion": m["cluster"]["version"], "k": m["cluster"]["k"],
            "featureSchemaVersion": m["featureSchema"]["version"],
            "servingPolicyVersion": m["servingPolicyVersion"],
            "validationScope": "local-artifacts-and-declared-contracts",
            "inferenceVerified": False,
        }


def load_bundle(path, supported_policies=(POLICY_VERSION,)):
    path = Path(path)
    raw = read_bytes(path)
    m = parse_json(raw, str(path))
    files = {path.name: raw}
    used_paths = {path.resolve()}

    def artifact(ref, label, as_json=True):
        fields(ref, "path sha256", label)
        checksum(ref["sha256"], label + ".sha256")
        target = local_file(path.parent, ref["path"])
        require(target not in used_paths, f"{label}: reused artifact path")
        used_paths.add(target)
        data = read_bytes(target)
        require(digest(data) == ref["sha256"], f"{label}: checksum mismatch")
        files[target.relative_to(path.parent.resolve()).as_posix()] = data
        return parse_json(data, label) if as_json else data

    fields(m, "schemaVersion bundleId kind surface feedAiModelId userFeedAiModelId encoder cluster featureSchema ranker inputContract policyVersion servingPolicyVersion distributionFormat codeCommit", "bundle")
    require(m["schemaVersion"] == "local-bundle-v1", "unsupported bundle schemaVersion")
    require(m["kind"] in ("rules", "trained"), "unsupported bundle kind")
    require(m["surface"] in ("feed", "profile"), "invalid surface")
    for key in ("bundleId", "policyVersion", "servingPolicyVersion"):
        name(m[key], key)
    require(m["servingPolicyVersion"] in supported_policies, "unsupported servingPolicyVersion")
    if m["servingPolicyVersion"] == POLICY_VERSION:
        require(m["surface"] == "feed", "feed policy cannot serve profile")
    require(m["distributionFormat"] == "full-nonzero-v1", "unsupported distributionFormat")
    for key in ("feedAiModelId", "userFeedAiModelId"):
        identifier(m[key], key)  # Declared IDs only; DB relations are checked by the future writer.
    require((m["kind"] == "rules" and m["codeCommit"] is None)
            or (isinstance(m["codeCommit"], str) and re.fullmatch(r"[a-f0-9]{40}", m["codeCommit"]) is not None),
            "codeCommit: expected commit SHA (rules may use null)")

    encoder = m["encoder"]
    fields(encoder, "name checkpointRevision preprocessVersion dimension weights", "encoder")
    for key in ("name", "checkpointRevision", "preprocessVersion"):
        name(encoder[key], "encoder." + key)
    integer(encoder["dimension"], "encoder.dimension", 1)
    require(encoder["dimension"] <= 16_384, "encoder.dimension exceeds local limit")
    if m["kind"] == "trained":
        artifact(encoder["weights"], "encoder.weights", as_json=False)
    else:
        require(encoder["weights"] is None, "rules bundle must not declare encoder weights")

    cluster = m["cluster"]
    fields(cluster, "version k dimension fitDatasetVersion artifact", "cluster")
    name(cluster["version"], "cluster.version")
    name(cluster["fitDatasetVersion"], "cluster.fitDatasetVersion")
    integer(cluster["k"], "cluster.k", 1)
    require(cluster["k"] <= 10_000, "cluster.k exceeds local limit")
    integer(cluster["dimension"], "cluster.dimension", 1)
    require(cluster["dimension"] == encoder["dimension"], "encoder/cluster dimension mismatch")
    centroids = artifact(cluster["artifact"], "cluster.artifact")
    fields(centroids, "clusterVersion k dimension encoderName checkpointRevision preprocessVersion values", "centroids")
    for key, expected in (("clusterVersion", cluster["version"]), ("k", cluster["k"]),
                          ("dimension", encoder["dimension"]), ("encoderName", encoder["name"]),
                          ("checkpointRevision", encoder["checkpointRevision"]),
                          ("preprocessVersion", encoder["preprocessVersion"])):
        require(type(centroids[key]) is type(expected) and centroids[key] == expected, f"centroids.{key}: mismatch")
    require(isinstance(centroids["values"], list) and len(centroids["values"]) == cluster["k"], "centroid count/K mismatch")
    for vector in centroids["values"]:
        require(isinstance(vector, list) and len(vector) == encoder["dimension"], "centroid dimension mismatch")
        require(all(type(v) in (int, float) and abs(v) <= sys.float_info.max and math.isfinite(v) for v in vector),
                "non-finite or non-numeric centroid")

    feature = m["featureSchema"]
    fields(feature, "version artifact", "featureSchema")
    name(feature["version"], "featureSchema.version")
    schema = artifact(feature["artifact"], "featureSchema.artifact")
    fields(schema, "version features normalization missingPolicy", "feature schema")
    require(schema["version"] == feature["version"], "feature schema version mismatch")
    for key in ("normalization", "missingPolicy"):
        name(schema[key], "feature schema." + key)
    require(isinstance(schema["features"], list), "features: expected ordered array")
    order = []
    for f in schema["features"]:
        fields(f, "name meaning", "feature")
        name(f["name"], "feature.name")
        require(isinstance(f["meaning"], str) and bool(f["meaning"].strip()), "feature.meaning required")
        order.append(f["name"])
    require(len(order) == len(set(order)), "duplicate feature name")

    ranker = m["ranker"]
    fields(ranker, "kind version artifact", "ranker")
    require(ranker["kind"] == ("uniform-rule" if m["kind"] == "rules" else "lightgbm"), "bundle/ranker kind mismatch")
    name(ranker["version"], "ranker.version")
    contract = artifact(ranker["artifact"], "ranker.artifact")
    fields(contract, "kind version clusterVersion k dimension featureSchemaVersion featureSchemaSha256 featureOrder model", "ranker contract")
    for key, expected in (("kind", ranker["kind"]), ("version", ranker["version"]),
                          ("clusterVersion", cluster["version"]), ("k", cluster["k"]),
                          ("dimension", encoder["dimension"]), ("featureSchemaVersion", feature["version"]),
                          ("featureSchemaSha256", feature["artifact"]["sha256"]), ("featureOrder", order)):
        require(type(contract[key]) is type(expected) and contract[key] == expected, f"ranker.{key}: mismatch")
    if m["kind"] == "trained":
        require(bool(order), "trained ranker requires features")
        artifact(contract["model"], "ranker.model", as_json=False)
    else:
        require(not order and contract["model"] is None, "uniform rule must not declare learned features/model")

    inputs = m["inputContract"]
    fields(inputs, "requiredSources maxInputLagSecondsBySource", "inputContract")
    sources, lags = inputs["requiredSources"], inputs["maxInputLagSecondsBySource"]
    require(isinstance(sources, list) and bool(sources), "requiredSources: expected nonempty array")
    for source in sources:
        name(source, "required source")
    require(len(sources) == len(set(sources)), "duplicate required source")
    require(isinstance(lags, dict) and set(lags) == set(sources), "input lag/source mismatch")
    for lag in lags.values():
        integer(lag, "max input lag", 1)
        require(lag <= 365 * 86400, "max input lag exceeds local limit")
    return Bundle(m, digest(raw), files)


def validate_compatibility(bundle, snapshot):
    require(snapshot.manifest["kind"] == "synthetic", "cache replay has no verified watermark; bundle run is unsupported")
    m, s = bundle.manifest, snapshot.manifest
    require(m["cluster"]["version"] == s["clusterVersion"], "bundle/snapshot clusterVersion mismatch")
    require(m["cluster"]["k"] == s["k"], "bundle/snapshot K mismatch")
    inputs = m["inputContract"]
    sources = s["sources"]
    require(set(inputs["requiredSources"]) <= set(sources), "snapshot missing required source")
    try:
        deadline = min(timestamp(sources[key]["completeThrough"], key) + timedelta(seconds=inputs["maxInputLagSecondsBySource"][key])
                       for key in inputs["requiredSources"])
    except OverflowError as exc:
        raise ContractError("inputFreshUntil exceeds supported timestamp range") from exc
    return {"inputFreshUntil": deadline.isoformat(), "freshnessEnforced": False}


def validate_executable(bundle):
    require(bundle.manifest["kind"] == "rules", "trained model inference is not implemented")
    require(bundle.manifest["servingPolicyVersion"] == POLICY_VERSION and bundle.manifest["surface"] == "feed",
            "bundle has no local execution adapter")
    require(set(bundle.manifest["inputContract"]["requiredSources"]) == {"feeds", "viewers"},
            "uniform feed policy requires feeds and viewers sources")
