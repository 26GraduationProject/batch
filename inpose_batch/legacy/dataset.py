"""Offline dataset contract from teams@0d3c294."""
import bisect
from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta
import numpy as np
WINDOW = timedelta(minutes=10)
@dataclass
class Dataset:
    actions: dict          # userId → 시간순 [(ts, feedId, action)]
    events: list           # [(userId, feedId, 연락 시각, 받는 사람)] 연락으로 이어진 피드
    first_contact: dict    # (보낸 사람, 받는 사람) → 첫 메시지 시각 (방향 무관 최초 기준으로 양쪽 저장)
    owner_of: dict
    created_of: dict
    deleted: set
    type_of: dict
    row_of: dict           # feedId → 임베딩 행
    feed_ids: np.ndarray
    embeddings: np.ndarray # L2 정규화 (N, D) float32
    cluster_of: dict
    eligible_lang: dict    # 추천 가능한 feedId → 작성자 언어
    language_of: dict
    area_of: dict          # userId → 지역 집합
    field_of: dict         # userId → 분야 집합
    sex_of: dict
    pay_of: dict


def build_events(raw, window=WINDOW):
    owner_of = {f: u for f, u, _, _ in raw["feeds"]}
    first = {(u, t): ts for u, t, ts in raw["pairs"]}
    views = defaultdict(list)
    for u, f, ts in raw["views"]:
        views[u].append((ts, f))
    for lst in views.values():
        lst.sort()
    start = min(r[2] for r in raw["views"])
    end = max(r[2] for r in raw["views"])
    events = []
    for (u, t), ts in first.items():
        if u == t or not (start <= ts <= end):
            continue
        rev = first.get((t, u))
        if rev is not None and rev <= ts:
            continue
        lst = views.get(u, [])
        lo, hi = bisect.bisect_left(lst, (ts - window,)), bisect.bisect_right(lst, (ts, float("inf")))
        for f in {f for _, f in lst[lo:hi] if owner_of.get(f) == t}:
            events.append((u, f, ts, t))
    # 두 사람 사이 첫 연락 시각 (이미 연락한 상대를 후보에서 빼는 데 사용)
    contact = {}
    for (u, t), ts in first.items():
        contact[(u, t)] = min(ts, first.get((t, u), ts))
    return events, contact

