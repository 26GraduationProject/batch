"""Local composition of independent preference generation and feed selection."""

from .distribution import UniformPreferenceScorer
from .feed_selector import FeedSelector, POLICY_VERSION as WEIGHTED_POLICY_VERSION

SOURCE_COMMIT = "0d3c2945ea487db95f1468a22a922b8af8db3cbf"
POLICY_VERSION = "synthetic-uniform-feed-v1"


def recommend(snapshot, viewer_id, limit=20):
    preference = UniformPreferenceScorer().score(snapshot, viewer_id)
    selected = FeedSelector().select(snapshot, preference, limit)
    # Preserve the original smoke result contract and byte-for-byte fixture output.
    return {
        "schemaVersion": "offline-result-v1", "mode": snapshot.manifest["kind"] + "-rules-baseline", "surface": "feed",
        "legacyReproduction": False, "referenceSourceCommit": SOURCE_COMMIT,
        "servingPolicyVersion": POLICY_VERSION, "input": snapshot.summary(), "viewerId": viewer_id,
        "preference": {key: preference[key] for key in ("status", "source", "coordinates")},
        "selection": selected["selection"], "items": selected["items"],
    }


def select_from_preference(snapshot, preference, limit=20):
    selected = FeedSelector().select(snapshot, preference, limit)
    return {
        "schemaVersion": "offline-result-v1", "mode": snapshot.manifest["kind"] + "-distribution-reference", "surface": "feed",
        "legacyReproduction": False, "referenceSourceCommit": SOURCE_COMMIT,
        "servingPolicyVersion": WEIGHTED_POLICY_VERSION, "input": snapshot.summary(),
        "viewerId": preference["userId"], "preference": preference, **selected,
    }
