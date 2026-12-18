import { useCallback, useEffect, useState } from "react";
import { getRequests, getStats, type RequestPage, type Stats } from "../api";
import { count, ms, percent, time } from "../format";
import { CatchesByType, CatchesPerDay } from "./Charts";

const RANGES = [
  { label: "Last 24 hours", hours: 24 },
  { label: "Last 7 days", hours: 24 * 7 },
  { label: "Last 30 days", hours: 24 * 30 },
  { label: "All time", hours: 0 },
] as const;
const PAGE = 20;
const REFRESH_MS = 15_000;

export default function Dashboard() {
  const [hours, setHours] = useState<number>(24 * 7);
  const [offset, setOffset] = useState(0);
  const [stats, setStats] = useState<Stats | null>(null);
  const [page, setPage] = useState<RequestPage | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const since = hours ? new Date(Date.now() - hours * 3600_000) : undefined;
      const [s, p] = await Promise.all([getStats(since), getRequests(PAGE, offset)]);
      setStats(s);
      setPage(p);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [hours, offset]);

  useEffect(() => {
    // Initial load plus polling: the fetch's state updates land asynchronously.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
    const id = window.setInterval(load, REFRESH_MS);
    return () => window.clearInterval(id);
  }, [load]);

  if (error && !stats) {
    return (
      <div className="card empty">
        <p className="error">Could not reach the SHOJI proxy: {error}</p>
        <p className="muted small">
          Start it with <code>python -m shoji</code>.
        </p>
      </div>
    );
  }
  if (!stats || !page) return <p className="muted">Loading…</p>;
  if (!stats.enabled) return <AuditOff />;

  return (
    <div className="grid">
      <div className="row">
        <label className="small muted" htmlFor="range">
          Time range
        </label>
        <select id="range" value={hours} onChange={(e) => setHours(Number(e.target.value))}>
          {RANGES.map((r) => (
            <option key={r.hours} value={r.hours}>
              {r.label}
            </option>
          ))}
        </select>
        <span className="spacer" />
        {error && <span className="error small">Refresh failed: {error}</span>}
        <button className="ghost small" onClick={() => void load()}>
          Refresh
        </button>
      </div>

      <div className="tiles">
        <Tile label="Requests" value={count(stats.requests)} />
        <Tile label="Personal data caught" value={count(stats.entities)} note="values replaced" />
        <Tile
          label="Requests with personal data"
          value={percent(stats.requests_with_entities, stats.requests)}
          note={`${count(stats.requests_with_entities)} of ${count(stats.requests)}`}
        />
        <Tile
          label="Redaction time, median"
          value={ms(stats.latency_ms.redaction.p50)}
          note={`p95 ${ms(stats.latency_ms.redaction.p95)}`}
        />
        <Tile
          label="Errors"
          value={count(stats.errors)}
          note={percent(stats.errors, stats.requests) + " of requests"}
        />
      </div>

      {stats.requests === 0 ? (
        <div className="card empty muted">
          No requests in this time range. Send one through the proxy or try the playground.
        </div>
      ) : (
        <div className="grid two">
          <section className="card">
            <h2>Personal data caught per day</h2>
            <p className="sub">Values replaced with placeholders, all types, UTC days</p>
            <CatchesPerDay days={stats.by_day} />
          </section>
          <section className="card">
            <h2>Caught by type</h2>
            <p className="sub">In this time range</p>
            {Object.keys(stats.by_type).length ? (
              <CatchesByType byType={stats.by_type} />
            ) : (
              <p className="muted small">Nothing caught yet.</p>
            )}
          </section>
        </div>
      )}

      <section className="card">
        <h2>Latency</h2>
        <p className="sub">
          What SHOJI adds (redaction) next to what the provider takes (upstream)
        </p>
        <table style={{ maxWidth: 520 }}>
          <thead>
            <tr>
              <th>Stage</th>
              <th className="num">Median</th>
              <th className="num">p95</th>
            </tr>
          </thead>
          <tbody>
            {(
              [
                ["Redaction (SHOJI)", stats.latency_ms.redaction],
                ["Upstream (provider)", stats.latency_ms.upstream],
                ["Total", stats.latency_ms.total],
              ] as const
            ).map(([name, p]) => (
              <tr key={name}>
                <td>{name}</td>
                <td className="num">{ms(p.p50)}</td>
                <td className="num">{ms(p.p95)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="card">
        <div className="row">
          <h2>Request history</h2>
          <span className="spacer" />
          <span className="small muted">
            {page.total ? `${offset + 1}–${offset + page.items.length} of ${count(page.total)}` : ""}
          </span>
          <button
            className="ghost small"
            disabled={offset === 0}
            onClick={() => setOffset(Math.max(0, offset - PAGE))}
          >
            Newer
          </button>
          <button
            className="ghost small"
            disabled={offset + PAGE >= page.total}
            onClick={() => setOffset(offset + PAGE)}
          >
            Older
          </button>
        </div>
        <p className="sub">Metadata only: no prompt or reply text and no values are stored</p>
        <RequestTable page={page} />
      </section>
    </div>
  );
}

function Tile({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="card tile">
      <div className="label">{label}</div>
      <div className="value">{value}</div>
      {note && <div className="note">{note}</div>}
    </div>
  );
}

function RequestTable({ page }: { page: RequestPage }) {
  if (!page.items.length) return <p className="muted small">No requests yet.</p>;
  return (
    <div style={{ overflowX: "auto" }}>
      <table>
        <thead>
          <tr>
            <th>Time</th>
            <th>Route</th>
            <th>Model</th>
            <th>Status</th>
            <th>Caught</th>
            <th className="num">Redaction</th>
            <th className="num">Upstream</th>
          </tr>
        </thead>
        <tbody>
          {page.items.map((r) => {
            const failed = r.error_type !== null || (r.status ?? 500) >= 400;
            return (
              <tr key={`${r.request_id}-${r.started_at}`}>
                <td style={{ whiteSpace: "nowrap" }}>{time(r.started_at)}</td>
                <td>
                  {r.route}
                  {r.stream ? " · stream" : ""}
                </td>
                <td>{r.model ?? <span className="muted">–</span>}</td>
                <td className={failed ? "status-err" : undefined}>
                  {failed ? `✕ ${r.status ?? ""} ${r.error_type ?? ""}` : `✓ ${r.status}`}
                </td>
                <td>
                  {Object.entries(r.entity_counts).map(([t, n]) => (
                    <span key={t} className="chip">
                      {t} {n}
                    </span>
                  ))}
                  {r.entity_total === 0 && <span className="muted">none</span>}
                </td>
                <td className="num">{ms(r.redaction_ms)}</td>
                <td className="num">{ms(r.upstream_latency_ms)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function AuditOff() {
  return (
    <div className="card empty">
      <h2>The audit log is off</h2>
      <p className="muted">
        The dashboard reads SHOJI&apos;s audit log, which stores request metadata only. Turn it on
        and restart the proxy:
      </p>
      <p>
        <code>SHOJI_AUDIT_DB=shoji_audit.db python -m shoji</code>
      </p>
      <p className="muted small">The playground works without it.</p>
    </div>
  );
}
