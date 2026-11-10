"""Pure conversion multiplier from teams@0d3c294."""
WINDOW = "10분"
SHRINK = 1000
CLIP = (0.5, 2.0)


def multipliers_from_rows(rows, window=WINDOW):
    """rows: [{"clusterId", "views", window: 연락 수}] → {clusterId: 배수}"""
    total_views = sum(r["views"] for r in rows)
    total_contacts = sum(r[window] for r in rows)
    if not total_views or not total_contacts:
        return {}
    overall = total_contacts / total_views
    out = {}
    for r in rows:
        rate = (r[window] + SHRINK * overall) / (r["views"] + SHRINK)
        out[r["clusterId"]] = min(CLIP[1], max(CLIP[0], rate / overall))
    return out

