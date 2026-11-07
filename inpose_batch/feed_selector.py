"""Pure bounded feed selection reference over a validated full preference p."""

from collections import Counter, defaultdict
from fractions import Fraction
import math

from .common import fields, integer, require, timestamp
from .distribution import validate_preference

POLICY_VERSION = "synthetic-weighted-feed-v1"
TOP_CLUSTERS = 50
ROWS_PER_CLUSTER = 100
MAX_PER_OWNER = 2


def allocate_slots(coordinates, limit):
    """Largest remainder over decimal weight representations; cluster ID ties."""
    integer(limit, "limit", 1)
    require(limit <= 500 and isinstance(coordinates, list) and 0 < len(coordinates) <= TOP_CLUSTERS,
            "slot allocation exceeds policy bounds")
    seen = set()
    for coordinate in coordinates:
        fields(coordinate, "clusterId weight", "slot coordinate")
        integer(coordinate["clusterId"], "clusterId")
        require(coordinate["clusterId"] not in seen, "duplicate slot clusterId")
        seen.add(coordinate["clusterId"])
        require(type(coordinate["weight"]) in (int, float) and 0 < coordinate["weight"] <= 1,
                "invalid slot weight")
    weights = [Fraction(str(c["weight"])) for c in coordinates]
    total = sum(weights)
    exact = [w * limit / total for w in weights]
    slots = [value.numerator // value.denominator for value in exact]
    order = sorted(range(len(slots)), key=lambda i: (-(exact[i] - slots[i]), coordinates[i]["clusterId"]))
    for i in order[:limit - sum(slots)]:
        slots[i] += 1
    return {c["clusterId"]: slots[i] for i, c in enumerate(coordinates)}


class FeedSelector:
    def select(self, snapshot, preference, limit=20):
        validate_preference(preference)
        integer(limit, "limit", 1)
        require(limit <= 500, "limit must be <= 500")
        require(preference["inputSnapshotSha256"] == snapshot.manifest_sha256, "preference/snapshot hash mismatch")
        require(preference["clusterVersion"] == snapshot.manifest["clusterVersion"], "preference/snapshot clusterVersion mismatch")
        require(preference["k"] == snapshot.manifest["k"], "preference/snapshot K mismatch")
        viewer_id = preference["userId"]
        viewer = next((v for v in snapshot.viewers if v["userId"] == viewer_id), None)
        require(viewer is not None, "viewer absent from snapshot; eligibility context required")
        top = sorted(preference["coordinates"], key=lambda c: (-c["weight"], c["clusterId"]))[:TOP_CLUSTERS]
        clusters = [c["clusterId"] for c in top]
        groups = defaultdict(list)
        cluster_set = set(clusters)
        for row in snapshot.feeds:
            if row["clusterId"] in cluster_set:
                groups[row["clusterId"]].append(row)
        for cid in clusters:
            groups[cid].sort(key=lambda r: (timestamp(r["feedCreatedAt"], "feedCreatedAt"), int(r["feedId"])), reverse=True)
            groups[cid] = groups[cid][:ROWS_PER_CLUSTER]
        searched = sum(len(groups[c]) for c in clusters)
        excluded_feeds = set(viewer["excludedFeedIds"])
        excluded_users = set(viewer["excludedUserIds"]) | {viewer_id}
        owners, pointers = Counter(), Counter()
        selected = defaultdict(list)

        def take(cid, count):
            got = 0
            while got < count and pointers[cid] < len(groups[cid]):
                row = groups[cid][pointers[cid]]
                pointers[cid] += 1
                owner = row["ownerUserId"]
                if (not row["eligible"] or row["assetRevision"] != row["currentAssetRevision"]
                        or row["feedId"] in excluded_feeds or owner in excluded_users
                        or owners[owner] >= MAX_PER_OWNER):
                    continue
                selected[cid].append(row)
                owners[owner] += 1
                got += 1
            return got

        requested = allocate_slots(top, limit) if top else {}
        short = limit - sum(take(c, requested[c]) for c in clusters)
        for cid in clusters:
            short -= take(cid, short)
            if short == 0:
                break
        positioned = [
            (Fraction(2 * i + 1, 2 * len(selected[c])), c, row)
            for c in clusters for i, row in enumerate(selected[c])
        ]
        positioned.sort(key=lambda entry: (entry[0], entry[1]))
        return {
            "selection": {
                "requestedCount": limit, "searchedRows": searched, "searchClusterCount": len(clusters),
                "rowsPerClusterLimit": ROWS_PER_CLUSTER, "maxPerOwner": MAX_PER_OWNER,
                "shortfall": short,
                "slots": [{"clusterId": c, "requested": requested[c], "selected": len(selected[c])} for c in clusters],
            },
            "items": [{"targetType": "feed", "targetId": row["feedId"], "ownerUserId": row["ownerUserId"],
                       "clusterId": cid, "rank": rank} for rank, (_, cid, row) in enumerate(positioned, 1)],
            "retainedMass": math.fsum(c["weight"] for c in top),
            "fallbackReason": "missing-preference" if preference["status"] == "missing" else None,
        }
