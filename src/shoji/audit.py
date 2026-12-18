"""The audit log: one row per request in SQLite, and the queries the dashboard reads.

A row holds what a ``RequestRecord`` holds (ids, model, status, timings, counts per entity
type) and nothing else: no prompt or reply text, no detected values, no placeholders. The
schema uses only portable types (TEXT, INTEGER, REAL) so it moves to Postgres unchanged.

Turned on with ``SHOJI_AUDIT_DB``; the log is added to the proxy's capture sinks.
"""

import os
import sqlite3
import threading
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from shoji.capture import RequestRecord

_SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_requests (
    id INTEGER PRIMARY KEY,
    request_id TEXT NOT NULL,
    route TEXT NOT NULL,
    started_at TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT,
    stream INTEGER NOT NULL,
    status INTEGER,
    error_type TEXT,
    upstream_latency_ms REAL,
    total_latency_ms REAL,
    redaction_ms REAL,
    entity_total INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS audit_requests_started_at ON audit_requests (started_at);
CREATE TABLE IF NOT EXISTS audit_entities (
    request_row INTEGER NOT NULL REFERENCES audit_requests (id) ON DELETE CASCADE,
    entity_type TEXT NOT NULL,
    count INTEGER NOT NULL,
    PRIMARY KEY (request_row, entity_type)
);
"""

_COLUMNS = (
    "request_id",
    "route",
    "started_at",
    "provider",
    "model",
    "stream",
    "status",
    "error_type",
    "upstream_latency_ms",
    "total_latency_ms",
    "redaction_ms",
)


def percentile(values: list[float], q: float) -> float | None:
    """The ``q``-th percentile (0-100) by linear interpolation; None for no values."""
    if not values:
        return None
    s = sorted(values)
    k = (len(s) - 1) * q / 100
    lo = int(k)
    hi = min(lo + 1, len(s) - 1)
    return round(s[lo] + (s[hi] - s[lo]) * (k - lo), 2)


def _utc_iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat()


class AuditLog:
    """A SQLite audit log; also a capture sink (call it with a record). Thread-safe."""

    def __init__(self, path: str | Path) -> None:
        if str(path) != ":memory:" and not Path(path).exists():
            # Owner-only, like the vault: it holds no values, but it is still usage data.
            os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.executescript(_SCHEMA)
        self._lock = threading.Lock()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def __call__(self, record: RequestRecord) -> None:
        self.write(record)

    def write(self, record: RequestRecord) -> None:
        d = record.to_dict()
        row = [d[c] for c in _COLUMNS]
        row[_COLUMNS.index("stream")] = int(bool(d["stream"]))
        counts = {str(t): int(n) for t, n in record.entity_counts.items() if n}
        with self._lock:
            self._db.execute("BEGIN")
            try:
                cur = self._db.execute(
                    f"INSERT INTO audit_requests ({', '.join(_COLUMNS)}, entity_total) "
                    f"VALUES ({', '.join('?' * len(_COLUMNS))}, ?)",
                    (*row, sum(counts.values())),
                )
                self._db.executemany(
                    "INSERT INTO audit_entities (request_row, entity_type, count) VALUES (?, ?, ?)",
                    [(cur.lastrowid, t, n) for t, n in sorted(counts.items())],
                )
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise

    def stats(self, since: datetime | None = None) -> dict[str, Any]:
        """Totals, catches per type and per day, and latency percentiles since ``since``."""
        where, args = ("WHERE started_at >= ?", (_utc_iso(since),)) if since else ("", ())
        joined_where = where.replace("started_at", "r.started_at")
        with self._lock:
            rows = self._db.execute(
                "SELECT id, substr(started_at, 1, 10), status, error_type, "
                "upstream_latency_ms, redaction_ms, total_latency_ms, entity_total "
                f"FROM audit_requests {where} ORDER BY started_at",
                args,
            ).fetchall()
            entity_rows = self._db.execute(
                "SELECT r.id, e.entity_type, e.count FROM audit_entities e "
                f"JOIN audit_requests r ON r.id = e.request_row {joined_where}",
                args,
            ).fetchall()

        day_of = {r[0]: r[1] for r in rows}
        by_type: Counter[str] = Counter()
        by_day_type: dict[str, Counter[str]] = {}
        for row_id, entity_type, count in entity_rows:
            by_type[entity_type] += count
            by_day_type.setdefault(day_of[row_id], Counter())[entity_type] += count

        days: dict[str, dict[str, Any]] = {}
        for _, day, status, error_type, *_rest, entity_total in rows:
            d = days.setdefault(day, {"day": day, "requests": 0, "errors": 0, "entities": 0})
            d["requests"] += 1
            d["errors"] += int(_is_error(status, error_type))
            d["entities"] += entity_total
        for day, d in days.items():
            d["by_type"] = dict(sorted(by_day_type.get(day, Counter()).items()))

        def lat(i: int, reached_upstream: bool = False) -> dict[str, float | None]:
            values = [
                r[i]
                for r in rows
                if r[i] is not None and (r[4] is not None or not reached_upstream)
            ]
            return {"p50": percentile(values, 50), "p95": percentile(values, 95)}

        return {
            "requests": len(rows),
            "errors": sum(_is_error(r[2], r[3]) for r in rows),
            "entities": sum(r[7] for r in rows),
            "requests_with_entities": sum(1 for r in rows if r[7]),
            "by_type": dict(by_type.most_common()),
            "by_day": list(days.values()),
            # "total" only over requests that reached the provider: a playground run that
            # never called the LLM would otherwise pull the median down.
            "latency_ms": {"upstream": lat(4), "redaction": lat(5), "total": lat(6, True)},
        }

    def requests(self, limit: int = 50, offset: int = 0) -> dict[str, Any]:
        """One page of request history, newest first, with each request's counts per type."""
        with self._lock:
            total = self._db.execute("SELECT count(*) FROM audit_requests").fetchone()[0]
            rows = self._db.execute(
                f"SELECT id, {', '.join(_COLUMNS)}, entity_total FROM audit_requests "
                "ORDER BY started_at DESC, id DESC LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
            ids = [r[0] for r in rows]
            counts: dict[int, dict[str, int]] = {i: {} for i in ids}
            if ids:
                for row_id, entity_type, count in self._db.execute(
                    "SELECT request_row, entity_type, count FROM audit_entities "
                    f"WHERE request_row IN ({', '.join('?' * len(ids))}) ORDER BY entity_type",
                    ids,
                ):
                    counts[row_id][entity_type] = count
        items = []
        for r in rows:
            item = dict(zip(_COLUMNS, r[1:-1], strict=True))
            item["stream"] = bool(item["stream"])
            item["entity_total"] = r[-1]
            item["entity_counts"] = counts[r[0]]
            items.append(item)
        return {"total": total, "limit": limit, "offset": offset, "items": items}


def empty_stats() -> dict[str, Any]:
    """What ``AuditLog.stats`` returns for an empty log, without opening one."""
    none = {"p50": None, "p95": None}
    return {
        "requests": 0,
        "errors": 0,
        "entities": 0,
        "requests_with_entities": 0,
        "by_type": {},
        "by_day": [],
        "latency_ms": {"upstream": none, "redaction": dict(none), "total": dict(none)},
    }


def _is_error(status: int | None, error_type: str | None) -> bool:
    return error_type is not None or status is None or status >= 400
