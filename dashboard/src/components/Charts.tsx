import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
  type TooltipContentProps,
} from "recharts";
import type { DayStats } from "../api";
import { count, fillDays, shortDay } from "../format";

const AXIS_TICK = { fill: "var(--text-secondary)", fontSize: 12 };

function DayTooltip({ active, payload }: Partial<TooltipContentProps<number, string>>) {
  if (!active || !payload?.length) return null;
  const d = payload[0].payload as DayStats;
  const types = Object.entries(d.by_type).sort((a, b) => b[1] - a[1]);
  return (
    <div className="tooltip">
      <div className="t">{shortDay(d.day)}</div>
      <div>
        {count(d.entities)} caught in {count(d.requests)} requests
      </div>
      {types.map(([t, n]) => (
        <div key={t} className="muted">
          {t}: {count(n)}
        </div>
      ))}
    </div>
  );
}

/** Personal data caught per day: one series, so no legend; the title names it. */
export function CatchesPerDay({ days }: { days: DayStats[] }) {
  const data = fillDays(days, (day) => ({
    day,
    requests: 0,
    errors: 0,
    entities: 0,
    by_type: {},
  }));
  return (
    <figure style={{ margin: 0 }}>
      <div style={{ height: 220 }} aria-hidden="true">
        <ResponsiveContainer>
          <BarChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: -12 }}>
            <CartesianGrid vertical={false} stroke="var(--grid)" />
            <XAxis
              dataKey="day"
              tickFormatter={shortDay}
              tick={AXIS_TICK}
              axisLine={{ stroke: "var(--axis)" }}
              tickLine={false}
              minTickGap={16}
            />
            <YAxis
              allowDecimals={false}
              tick={AXIS_TICK}
              axisLine={false}
              tickLine={false}
              tickFormatter={count}
            />
            <Tooltip content={<DayTooltip />} cursor={{ fill: "var(--series-1-wash)" }} />
            <Bar
              dataKey="entities"
              fill="var(--series-1)"
              radius={[4, 4, 0, 0]}
              maxBarSize={24}
              isAnimationActive={false}
            />
          </BarChart>
        </ResponsiveContainer>
      </div>
      <TableView
        caption="Personal data caught per day"
        head={["Day", "Caught", "Requests"]}
        rows={data.map((d) => [shortDay(d.day), count(d.entities), count(d.requests)])}
      />
    </figure>
  );
}

function TypeTooltip({ active, payload }: Partial<TooltipContentProps<number, string>>) {
  if (!active || !payload?.length) return null;
  const d = payload[0].payload as { type: string; n: number };
  return (
    <div className="tooltip">
      <div className="t">{d.type}</div>
      <div>{count(d.n)} caught</div>
    </div>
  );
}

/** Catches by entity type, largest first, value at each bar's tip. */
export function CatchesByType({ byType }: { byType: Record<string, number> }) {
  const data = Object.entries(byType)
    .map(([type, n]) => ({ type, n }))
    .sort((a, b) => b.n - a.n);
  return (
    <figure style={{ margin: 0 }}>
      <div style={{ height: Math.max(120, data.length * 30 + 16) }} aria-hidden="true">
        <ResponsiveContainer>
          <BarChart data={data} layout="vertical" margin={{ top: 0, right: 40, bottom: 0, left: 0 }}>
            <XAxis type="number" hide allowDecimals={false} />
            <YAxis
              type="category"
              dataKey="type"
              width={104}
              tick={AXIS_TICK}
              axisLine={{ stroke: "var(--axis)" }}
              tickLine={false}
            />
            <Tooltip content={<TypeTooltip />} cursor={{ fill: "var(--series-1-wash)" }} />
            <Bar
              dataKey="n"
              fill="var(--series-1)"
              radius={[0, 4, 4, 0]}
              maxBarSize={18}
              isAnimationActive={false}
              label={{ position: "right", fill: "var(--text-primary)", fontSize: 12 }}
            />
          </BarChart>
        </ResponsiveContainer>
      </div>
      <TableView
        caption="Personal data caught by type"
        head={["Type", "Caught"]}
        rows={data.map((d) => [d.type, count(d.n)])}
      />
    </figure>
  );
}

/** The chart's numbers as a table, folded away: identity and values never rely on the picture. */
export function TableView({
  caption,
  head,
  rows,
}: {
  caption: string;
  head: string[];
  rows: (string | number)[][];
}) {
  return (
    <details className="small" style={{ marginTop: 8 }}>
      <summary className="muted">Table view</summary>
      <table>
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr>
            {head.map((h, i) => (
              <th key={h} className={i ? "num" : undefined}>
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={String(r[0])}>
              {r.map((c, i) => (
                <td key={i} className={i ? "num" : undefined}>
                  {c}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </details>
  );
}
