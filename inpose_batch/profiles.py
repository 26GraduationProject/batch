"""Offline profile recommendation: explicit eligibility, full h, bounded E2/E3.

Inputs are immutable, validated synthetic snapshots and context artifacts.
No model, database, image download or service writes occur here.
"""
from collections import Counter, defaultdict
import math

from .common import fields, identifier, integer, read_json, require, timestamp
from .distribution import validate_preference

POLICY_VERSION = "synthetic-profile-reciprocal-v1"
TOP_CLUSTERS = 50
ROWS_PER_CLUSTER = 100
SEARCH_BUDGET = 5000
CANDIDATE_LIMIT = 500


def _compatible(value, snapshot):
    for key, expected in (("inputSnapshotSha256", snapshot.manifest_sha256),
                          ("clusterVersion", snapshot.manifest["clusterVersion"]),
                          ("k", snapshot.manifest["k"])):
        require(value[key] == expected, f"profile {key} mismatch")


def validate_context(value, snapshot):
    fields(value, "schemaVersion inputSnapshotSha256 clusterVersion k users preferences", "profile context")
    expected = "cache-replay-profile-context-v1" if snapshot.manifest["kind"] == "cache-replay" else "synthetic-profile-context-v1"
    require(value["schemaVersion"] == expected, "unsupported profile context")
    _compatible(value, snapshot)
    integer(value["k"], "context.k", 1)
    require(isinstance(value["users"], list) and len(value["users"]) <= 100_000, "invalid profile users")
    users = {}
    for user in value["users"]:
        fields(user, "userId eligible type languageId areaIds fieldIds excludedUserIds", "profile user")
        uid = identifier(user["userId"], "userId")
        require(uid not in users, "duplicate profile userId")
        require(type(user["eligible"]) is bool, "profile eligibility must be explicit boolean")
        require(user["type"] in ("photo", "model", "beauty", "company", "normal", None), "invalid user type")
        if user["languageId"] is not None:
            identifier(user["languageId"], "languageId")
        for key in ("areaIds", "fieldIds", "excludedUserIds"):
            items = user[key]
            require(isinstance(items, list), f"{key} must be an array")
            for item in items:
                identifier(item, key)
            require(len(items) == len(set(items)), f"duplicate {key}")
        users[uid] = user
    require(isinstance(value["preferences"], list), "preferences must be an array")
    preferences = {}
    for preference in value["preferences"]:
        validate_preference(preference)
        _compatible(preference, snapshot)
        uid = preference["userId"]
        require(uid in users and uid not in preferences, "unknown/duplicate preference userId")
        preferences[uid] = preference
    # Missing is a state, not an omitted row that could hide processing failure.
    require(set(preferences) == set(users), "every profile user requires ready or missing preference")
    return value


def load_context(path, snapshot):
    context, sha = read_json(path)
    return validate_context(context, snapshot), sha


def _usable(feed):
    return feed["eligible"] and feed["assetRevision"] == feed["currentAssetRevision"]


class PortfolioDistributionBuilder:
    def build(self, snapshot, context):
        validate_context(context, snapshot)
        users = {u["userId"]: u for u in context["users"]}
        counts = defaultdict(Counter)
        seen = set()
        for feed in snapshot.feeds:
            require(feed["feedId"] not in seen, "duplicate feedId in portfolio input")
            seen.add(feed["feedId"])
            owner = feed["ownerUserId"]
            if owner in users and users[owner]["eligible"] and _usable(feed):
                counts[owner][feed["clusterId"]] += 1
        distributions = []
        for uid in sorted(users, key=int):
            count = counts[uid]
            total = sum(count.values())
            distributions.append({
                "kind": "h", "userId": uid, "status": "ready" if total else "missing",
                "sourceCount": total, "confidence": None,
                "missingReason": None if total else ("no-eligible-portfolio" if users[uid]["eligible"] else "ineligible-profile"),
                "coordinates": [{"clusterId": c, "weight": n / total} for c, n in sorted(count.items())],
            })
        return {
            "schemaVersion": "local-portfolios-v1", "inputSnapshotSha256": snapshot.manifest_sha256,
            "clusterVersion": snapshot.manifest["clusterVersion"], "k": snapshot.manifest["k"],
            "aggregationPolicy": "one-valid-feed-one-vote-v1", "distributions": distributions,
        }


def _coordinates(distribution):
    return {c["clusterId"]: c["weight"] for c in distribution["coordinates"]}


def _dot(a, b):
    if a["status"] != "ready" or b["status"] != "ready":
        return None
    right = _coordinates(b)
    return math.fsum(c["weight"] * right.get(c["clusterId"], 0) for c in a["coordinates"])


def metadata_score(viewer, candidate):
    # A deterministic fallback, not a learned probability or an inferred job rule.
    scores = []
    for key in ("areaIds", "fieldIds"):
        left, right = set(viewer[key]), set(candidate[key])
        if left and right:
            scores.append(len(left & right) / len(left | right))
    return sum(scores) / len(scores) if scores else 0.0


class ProfileRecommender:
    def __init__(self, snapshot, context):
        validate_context(context, snapshot)
        self.snapshot = snapshot
        self.users = {u["userId"]: u for u in context["users"]}
        self.viewer_exclusions = {v["userId"]: set(v["excludedUserIds"]) for v in snapshot.viewers}
        self.preferences = {p["userId"]: p for p in context["preferences"]}
        self.portfolios = PortfolioDistributionBuilder().build(snapshot, context)
        self.h = {h["userId"]: h for h in self.portfolios["distributions"]}
        self.index = defaultdict(list)
        for uid, h in self.h.items():
            for c in h["coordinates"]:
                self.index[c["clusterId"]].append((uid, c["weight"]))
        for rows in self.index.values():
            rows.sort(key=lambda row: (-row[1], int(row[0])))
        self.feeds = defaultdict(list)
        for feed in snapshot.feeds:
            if _usable(feed):
                self.feeds[feed["ownerUserId"]].append(feed)
        for feeds in self.feeds.values():
            feeds.sort(key=lambda f: (timestamp(f["feedCreatedAt"], "feedCreatedAt"), int(f["feedId"])), reverse=True)

    def recommend(self, viewer_id, limit=20):
        identifier(viewer_id, "viewerId")
        integer(limit, "limit", 1)
        require(limit <= CANDIDATE_LIMIT, "profile limit must be <= 500")
        require(viewer_id in self.users, "viewer absent from profile context")
        viewer = self.users[viewer_id]
        require(viewer["eligible"], "ineligible viewer")
        view = next((v for v in self.snapshot.viewers if v["userId"] == viewer_id), None)
        require(view is not None, "viewer absent from snapshot; exclusions required")
        excluded = set(view["excludedUserIds"]) | set(viewer["excludedUserIds"]) | {viewer_id}
        excluded_feeds = set(view["excludedFeedIds"])
        p = self.preferences[viewer_id]
        top = sorted(p["coordinates"], key=lambda c: (-c["weight"], c["clusterId"]))[:TOP_CLUSTERS]
        chosen, reasons = [], {}
        searched = 0
        cluster_rows = 0

        def allowed(uid):
            candidate = self.users[uid]
            return (uid not in excluded and candidate["eligible"]
                    and viewer_id not in candidate["excludedUserIds"]
                    and viewer_id not in self.viewer_exclusions.get(uid, set())
                    and (viewer["languageId"] is None or candidate["languageId"] == viewer["languageId"]))

        # Candidate set is selected once and shared by E2 and E3.
        for coordinate in top:
            rows = self.index[coordinate["clusterId"]][:ROWS_PER_CLUSTER]
            for uid, _ in rows:
                if searched >= SEARCH_BUDGET or len(chosen) >= CANDIDATE_LIMIT:
                    break
                searched += 1
                cluster_rows += 1
                if allowed(uid) and uid not in reasons:
                    reasons[uid] = "portfolio-cluster"
                    chosen.append(uid)
            if searched >= SEARCH_BUDGET or len(chosen) >= CANDIDATE_LIMIT:
                break
        fallback = sorted(self.users, key=lambda uid: (-metadata_score(viewer, self.users[uid]), int(uid)))
        for uid in fallback:
            if searched >= SEARCH_BUDGET or len(chosen) >= CANDIDATE_LIMIT:
                break
            # Counts returned fallback rows including excluded/duplicate rows.
            searched += 1
            if allowed(uid) and uid not in reasons:
                reasons[uid] = "metadata-fallback"
                chosen.append(uid)
        rows = []
        for uid in chosen:
            forward = _dot(p, self.h[uid])
            reverse = _dot(self.preferences[uid], self.h[viewer_id])
            metadata = metadata_score(viewer, self.users[uid])
            if forward is None:
                score, mode = metadata, "metadata"
            elif reverse is None:
                score, mode = forward, "forward-only"
            else:
                score, mode = math.sqrt(forward * reverse), "reciprocal"
            representative = next((f for f in self.feeds[uid] if f["feedId"] not in excluded_feeds), None)
            rows.append({
                "targetType": "profile", "targetId": uid,
                "representativeFeedId": representative["feedId"] if representative else None,
                "candidateSource": reasons[uid], "forward": forward, "reverse": reverse,
                "reciprocalScore": score if mode == "reciprocal" else None,
                "score": score, "scoreMode": mode, "metadataScore": metadata,
                "portfolioCount": self.h[uid]["sourceCount"], "type": self.users[uid]["type"],
            })

        def rank(reciprocal):
            scored = []
            for row in rows:
                item = dict(row)
                if not reciprocal:
                    item["scoreMode"] = "forward-only" if row["forward"] is not None else "metadata"
                    item["score"] = row["forward"] if row["forward"] is not None else row["metadataScore"]
                scored.append(item)
            # Metadata is a separate fallback tier: unlike probabilities it must
            # never displace a valid measured zero merely by using a different scale.
            scored.sort(key=lambda r: (r["scoreMode"] == "metadata", -r["score"], -r["metadataScore"], int(r["targetId"])))
            return [{**r, "rank": i} for i, r in enumerate(scored[:limit], 1)]

        return {
            "schemaVersion": "offline-profile-result-v1", "mode": self.snapshot.manifest["kind"] + "-profile-reference",
            "surface": "profile", "servingPolicyVersion": POLICY_VERSION, "viewerId": viewer_id,
            "input": self.snapshot.summary(), "preference": p, "portfolio": self.h[viewer_id],
            "selection": {"candidateIds": chosen, "candidateCount": len(chosen), "searchedRows": searched,
                          "clusterRows": cluster_rows, "fallbackRows": searched - cluster_rows,
                          "searchClusterCount": len(top), "candidateLimit": CANDIDATE_LIMIT,
                          "searchBudget": SEARCH_BUDGET, "rowsPerClusterLimit": ROWS_PER_CLUSTER,
                          "shortfall": max(0, limit - len(chosen)),
                          "candidateCountByType": dict(sorted(Counter(self.users[u]["type"] or "unknown" for u in chosen).items())),
                          "missingPortfolioCount": sum(self.h[u]["status"] == "missing" for u in chosen),
                          "missingPreferenceCount": sum(self.preferences[u]["status"] == "missing" for u in chosen)},
            "forward": rank(False), "reciprocal": rank(True),
        }
