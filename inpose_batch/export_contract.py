"""Versioned budgets and provenance shared by exporters and snapshot readers."""

from dataclasses import asdict, dataclass

from .common import checksum, fields, integer, name, require, timestamp


@dataclass(frozen=True)
class ExportLimits:
    page_size: int = 100
    max_rows: int = 10_000
    max_requests: int = 200
    max_retries: int = 2
    request_timeout_seconds: int = 5
    max_duration_seconds: int = 60

    def validate(self):
        caps = {"page_size": 1000, "max_rows": 100_000, "max_requests": 10_000,
                "max_retries": 5, "request_timeout_seconds": 60, "max_duration_seconds": 300}
        for key, value in asdict(self).items():
            integer(value, key, 0 if key == "max_retries" else 1)
            require(value <= caps[key], f"{key} exceeds local export cap")
        return self


def validate_extraction(value, manifest):
    fields(value, "contractVersion sourceSha256 windowStart readAt consistencyToken limits sources", "extraction")
    require(value["contractVersion"] == "bounded-fixture-export-v1", "unsupported extraction contract")
    checksum(value["sourceSha256"], "extraction.sourceSha256")
    name(value["consistencyToken"], "consistencyToken")
    start = timestamp(value["windowStart"], "windowStart")
    cutoff = timestamp(manifest["cutoff"], "cutoff")
    read_at = timestamp(value["readAt"], "readAt")
    require(start < cutoff <= read_at <= timestamp(manifest["createdAt"], "createdAt"), "invalid extraction time window")
    fields(value["limits"], "page_size max_rows max_requests max_retries request_timeout_seconds max_duration_seconds", "limits")
    limits = ExportLimits(**value["limits"]).validate()
    fields(value["sources"], "feeds viewers", "extraction.sources")
    for key, stats in value["sources"].items():
        fields(stats, "rowCount requests retries pages exhausted", f"extraction.{key}")
        for field in ("rowCount", "requests", "retries", "pages"):
            integer(stats[field], field)
        require(stats["exhausted"] is True, "partial extraction cannot be published")
        require(stats["rowCount"] == manifest["sources"][key]["rowCount"] <= limits.max_rows, "export row count mismatch/budget")
        require(1 <= stats["pages"] <= stats["requests"] <= limits.max_requests, "export request budget mismatch")
        require(stats["requests"] == stats["pages"] + stats["retries"], "export retry count mismatch")
        require(stats["retries"] <= stats["pages"] * limits.max_retries, "export retry budget mismatch")
        require(timestamp(manifest["sources"][key]["extractedAt"], "extractedAt") == read_at, "source read view mismatch")
