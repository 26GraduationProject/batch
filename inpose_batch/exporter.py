"""Bounded page transport for frozen, normalized synthetic source views.

No SQL adapter exists here. A future I/O adapter must enforce its own request
timeout; the coordinator can detect but cannot preempt a blocking driver call.
"""

from bisect import bisect_right
from copy import deepcopy
from dataclasses import asdict, dataclass
from pathlib import Path
import time
from typing import Protocol

from .common import ContractError, checksum, digest, encode_json, fields, identifier, name, read_json, require, timestamp, utcnow, write_new
from .export_contract import ExportLimits, validate_extraction


def row_key(record):
    fields(record, "rowId occurredAt committedAt value", "source record")
    identifier(record["rowId"], "rowId")
    occurred = timestamp(record["occurredAt"], "occurredAt")
    require(occurred <= timestamp(record["committedAt"], "committedAt"), "record committed before occurrence")
    require(isinstance(record["value"], dict), "record value must be an object")
    return occurred, int(record["rowId"])


@dataclass(frozen=True)
class SourcePage:
    consistency_token: str
    rows: tuple
    exhausted: bool


class PageSource(Protocol):
    consistency_token: str
    read_at: str
    source_sha256: str
    complete_through: dict

    def fetch_page(self, source, *, window_start, cutoff, after, limit, timeout_seconds) -> SourcePage: ...


class FrozenFixtureSource:
    """Indexes a small local fixture once; never queries an external system."""

    def __init__(self, path):
        value, self.source_sha256 = read_json(path)
        fields(value, "schemaVersion consistencyToken readAt sources", "source fixture")
        require(value["schemaVersion"] == "normalized-source-fixture-v1", "unsupported source fixture schema")
        self.consistency_token = name(value["consistencyToken"], "consistencyToken")
        self.read_at = value["readAt"]
        read_at = timestamp(self.read_at, "readAt")
        fields(value["sources"], "feeds viewers", "fixture.sources")
        self.complete_through, self.rows, self.keys = {}, {}, {}
        for source, data in value["sources"].items():
            fields(data, "completeThrough rows", source)
            through = timestamp(data["completeThrough"], "completeThrough")
            require(through <= read_at, "watermark exceeds read view")
            self.complete_through[source] = data["completeThrough"]
            require(isinstance(data["rows"], list) and len(data["rows"]) <= 100_000, "invalid source row count")
            seen, visible = set(), []
            for record in data["rows"]:
                key = row_key(record)
                require(record["rowId"] not in seen, "duplicate source rowId")
                seen.add(record["rowId"])
                committed = timestamp(record["committedAt"], "committedAt")
                if committed <= read_at:
                    visible.append(record)
                else:
                    require(key[0] >= through, "watermark claims an uncommitted record is complete")
            visible.sort(key=row_key)
            self.rows[source] = visible
            self.keys[source] = [row_key(row) for row in visible]

    def fetch_page(self, source, *, window_start, cutoff, after, limit, timeout_seconds):
        keys = self.keys[source]
        # Window start is inclusive; cursor comparison is strict and uses numeric IDs.
        index = bisect_right(keys, after if after is not None else (window_start, 0))
        stop = bisect_right(keys, (cutoff, 0))
        end = min(index + limit, stop)
        return SourcePage(self.consistency_token, tuple(self.rows[source][index:end]), end == stop)


def collect_source(adapter: PageSource, source, *, window_start, cutoff, limits, clock=time.monotonic):
    limits.validate()
    started = clock()
    cursor, rows, seen = None, [], set()
    stats = {"rowCount": 0, "requests": 0, "retries": 0, "pages": 0, "exhausted": False}
    token, read_at = adapter.consistency_token, timestamp(adapter.read_at, "readAt")
    while True:
        page_limit = min(limits.page_size, limits.max_rows - len(rows))
        require(page_limit > 0, "export row budget exhausted")
        for attempt in range(limits.max_retries + 1):
            remaining = limits.max_duration_seconds - (clock() - started)
            require(remaining > 0, "export duration budget exhausted")
            require(stats["requests"] < limits.max_requests, "export request budget exhausted")
            timeout = min(limits.request_timeout_seconds, remaining)
            stats["requests"] += 1
            call_start = clock()
            try:
                page = adapter.fetch_page(source, window_start=window_start, cutoff=cutoff,
                                          after=cursor, limit=page_limit, timeout_seconds=timeout)
                if clock() - call_start > timeout:
                    raise TimeoutError("page adapter exceeded request deadline")
                break
            except TimeoutError as exc:
                if attempt == limits.max_retries:
                    raise ContractError("export page retry budget exhausted") from exc
                stats["retries"] += 1
        require(clock() - started <= limits.max_duration_seconds, "export duration budget exhausted")
        require(isinstance(page, SourcePage) and page.consistency_token == token, "source consistency token changed")
        require(type(page.exhausted) is bool and isinstance(page.rows, tuple), "invalid source page")
        require(len(page.rows) <= page_limit, "adapter exceeded page size")
        require(page.rows or page.exhausted, "empty page without exhaustion cannot advance")
        require(len(rows) + len(page.rows) <= limits.max_rows, "export row budget exhausted")
        for record in page.rows:
            key = row_key(record)
            require(window_start <= key[0] < cutoff and timestamp(record["committedAt"], "committedAt") <= read_at,
                    "adapter returned row outside frozen window")
            require(cursor is None or key > cursor, "source cursor did not advance")
            require(record["rowId"] not in seen, "duplicate source rowId")
            value_id = "feedId" if source == "feeds" else "userId"
            require(record["value"].get(value_id) == record["rowId"], "normalized payload ID mismatch")
            seen.add(record["rowId"])
            rows.append(deepcopy(record["value"]))
            cursor = key
        stats["pages"] += 1
        if page.exhausted:
            stats.update(rowCount=len(rows), exhausted=True)
            return rows, stats


def export_snapshot(adapter: PageSource, *, output_dir, snapshot_id, cluster_version, k, window_start, cutoff,
                    limits=ExportLimits(), created_at=None):
    limits.validate()
    start_time, cutoff_time = timestamp(window_start, "windowStart"), timestamp(cutoff, "cutoff")
    read_at, token = adapter.read_at, adapter.consistency_token
    require(start_time < cutoff_time <= timestamp(read_at, "readAt"), "invalid export window/read view")
    name(snapshot_id, "snapshotId")
    name(cluster_version, "clusterVersion")
    name(token, "consistencyToken")
    checksum(adapter.source_sha256, "sourceSha256")
    fields(adapter.complete_through, "feeds viewers", "completeThrough")
    watermarks = dict(adapter.complete_through)
    for through in watermarks.values():
        require(timestamp(through, "completeThrough") <= cutoff_time, "watermark exceeds cutoff")
    output = Path(output_dir).absolute()
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        output.mkdir()
    except FileExistsError as exc:
        raise ContractError("export output already exists; choose a new directory") from exc
    write_new(output / ".export-started.json", encode_json({"startedAt": utcnow(), "snapshotId": snapshot_id}))
    try:
        manifest = {
            "schemaVersion": "synthetic-snapshot-v2", "snapshotId": snapshot_id, "kind": "synthetic",
            "clusterVersion": cluster_version, "k": k, "cutoff": cutoff,
            "createdAt": created_at or utcnow(), "sources": {},
            "extraction": {"contractVersion": "bounded-fixture-export-v1", "sourceSha256": adapter.source_sha256,
                           "windowStart": window_start, "readAt": read_at, "consistencyToken": token,
                           "limits": asdict(limits), "sources": {}},
        }
        for source in ("feeds", "viewers"):
            require(adapter.consistency_token == token and adapter.read_at == read_at and adapter.complete_through == watermarks,
                    "source view changed between tables")
            rows, stats = collect_source(adapter, source, window_start=start_time, cutoff=cutoff_time, limits=limits)
            raw = encode_json(rows)
            require(len(raw) <= 16 * 1024 * 1024, "export source exceeds local artifact size limit")
            write_new(output / f"{source}.json", raw)
            manifest["sources"][source] = {
                "path": f"{source}.json", "sha256": digest(raw), "rowCount": len(rows),
                "completeThrough": watermarks[source], "watermarkMethod": "synthetic-fixture-v1", "extractedAt": read_at,
            }
            manifest["extraction"]["sources"][source] = stats
        require(adapter.consistency_token == token and adapter.read_at == read_at and adapter.complete_through == watermarks,
                "source view changed during export")
        manifest["createdAt"] = created_at or utcnow()
        validate_extraction(manifest["extraction"], manifest)
        raw = encode_json(manifest)
        draft = output / ".manifest-pending.json"
        write_new(draft, raw)
        from .snapshot import load_snapshot
        load_snapshot(draft)  # Validate normalized payloads before exposing the completion marker.
        draft.unlink()
        write_new(output / "manifest.json", raw)
        return {"manifestPath": str(output / "manifest.json"), "manifestSha256": digest(raw),
                "snapshotId": snapshot_id, "extraction": manifest["extraction"]}
    except (Exception, KeyboardInterrupt) as exc:
        if not (output / "manifest.json").exists():
            write_new(output / ".export-failed.json", encode_json({"type": type(exc).__name__, "message": str(exc)}))
        raise
