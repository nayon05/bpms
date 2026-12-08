import { Area, CartesianGrid, ComposedChart, Legend, Line, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { BUSINESS_TZ } from "../../lib/dates";
import { formatMw } from "../../lib/format";
import { hasBand } from "../../lib/series";
import type { ChartPoint } from "../../lib/series";

const tick = (t: number) =>
  new Intl.DateTimeFormat("en-GB", { timeZone: BUSINESS_TZ, day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }).format(t);

const tooltipValue = (v: unknown): string => {
  if (typeof v === "number") return formatMw(v, 2);
  if (Array.isArray(v) && v.length === 2 && typeof v[0] === "number" && typeof v[1] === "number") return `${formatMw(v[0], 2)} to ${formatMw(v[1], 2)}`;
  return "\u2014";
};

/**
 * Gaps stay gaps (connectNulls=false). A data table with the same numbers is rendered next to this chart.
 * The shaded band is drawn ONLY for points that carry a complete, ordered interval from the server; it is never estimated here.
 */
export function ForecastChart({ points, originMs, bandLabel = "Interval" }: { points: ChartPoint[]; originMs: number | null; bandLabel?: string }) {
  const band = hasBand(points);
  return (
    <div role="img" aria-label={`Line chart of actual and forecast demand in megawatts over time${band ? ", with a shaded prediction interval around the forecast" : ""}`}>
      <ResponsiveContainer width="100%" height={320}>
        <ComposedChart data={points} margin={{ top: 8, right: 16, bottom: 8, left: 8 }}>
          <CartesianGrid strokeDasharray="3 3" />
          <XAxis dataKey="t" type="number" scale="time" domain={["dataMin", "dataMax"]} tickFormatter={tick} minTickGap={40} />
          <YAxis width={72} tickFormatter={(v: number) => formatMw(v, 0)} label={{ value: "MW", angle: -90, position: "insideLeft" }} />
          <Tooltip labelFormatter={(t: number) => tick(t)} formatter={(v) => tooltipValue(v)} />
          <Legend />
          {band && <Area type="monotone" dataKey="band" name={bandLabel} stroke="none" fill="#b91c1c" fillOpacity={0.15} connectNulls={false} isAnimationActive={false} />}
          <Line type="monotone" dataKey="actual" name="Actual" stroke="#1d4ed8" strokeWidth={2} dot={false} connectNulls={false} isAnimationActive={false} />
          <Line type="monotone" dataKey="forecast" name="Forecast" stroke="#b91c1c" strokeWidth={2} strokeDasharray="6 3" dot={{ r: 3 }} connectNulls={false} isAnimationActive={false} />
          {originMs !== null && <ReferenceLine x={originMs} stroke="#475569" strokeDasharray="2 2" label={{ value: "Forecast origin", position: "top", fontSize: 11 }} />}
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}
