"""Immutable local bundle registration; no deployment or head pointer."""

import os
from pathlib import Path
import shutil
import tempfile

from .bundle import load_bundle
from .common import digest, encode_json, local_file, name, read_bytes, read_json, require, utcnow, write_new


def register_bundle(bundle_path, registry_dir):
    bundle = load_bundle(bundle_path)
    root = Path(registry_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    destination = local_file(root, f"bundles/{bundle.manifest['bundleId']}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    feature = bundle.manifest["featureSchema"]
    feature_hash = feature["artifact"]["sha256"]
    feature_raw = next(raw for raw in bundle.files.values() if digest(raw) == feature_hash)
    feature_path = local_file(root, f"feature-schemas/{feature['version']}.json")
    try:
        write_new(feature_path, feature_raw)
    except FileExistsError:
        require(digest(read_bytes(feature_path)) == feature_hash,
                "feature schema version already registered with different contents; bump the version")

    def existing():
        receipt, _ = read_json(local_file(destination, "registration.json"))
        require(isinstance(receipt, dict) and receipt.get("manifestSha256") == bundle.manifest_sha256,
                "bundleId already registered with different contents; use a new bundleId")
        stored_manifest = receipt.get("manifestFile")
        name(stored_manifest, "registered manifest file")
        for relative, raw in bundle.files.items():
            if relative == Path(bundle_path).name:
                relative = stored_manifest
            require(digest(read_bytes(local_file(destination / "payload", relative))) == digest(raw),
                    f"registered bundle artifact changed: {relative}")
        return {**bundle.summary(), "manifestPath": str(destination / "payload" / stored_manifest), "reused": True}

    if destination.exists():
        return existing()
    staging = Path(tempfile.mkdtemp(prefix=".pending-", dir=destination.parent))
    try:
        for relative, raw in bundle.files.items():
            write_new(local_file(staging / "payload", relative), raw)
        write_new(staging / "registration.json", encode_json({
            "schemaVersion": "local-bundle-registration-v1", "registeredAt": utcnow(),
            **bundle.summary(), "manifestFile": Path(bundle_path).name,
            "artifacts": {key: digest(raw) for key, raw in bundle.files.items()},
        }))
        try:
            os.rename(staging, destination)  # Complete, nonempty directory; a concurrent winner cannot be replaced.
        except OSError:
            if destination.exists():
                return existing()
            raise
        return {**bundle.summary(), "manifestPath": str(destination / "payload" / Path(bundle_path).name), "reused": False}
    finally:
        if staging.exists():
            shutil.rmtree(staging)
