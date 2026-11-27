import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceArea,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { SpreadPoint } from "../types";

interface Props {
  points: SpreadPoint[];
  /** Percentile band from the loaded window; null when there is too little data. */
  band: { lower: number; upper: number } | null;
}

function formatTime(ms: number): string {
  const d = new Date(ms);
  return `${d.getHours().toString().padStart(2, "0")}:${d.getMinutes().toString().padStart(2, "0")}`;
}

export default function SpreadChart({ points, band }: Props) {
  if (points.length === 0) {
    return (
      <div className="flex h-56 items-center justify-center text-gray-500">
        No aligned candles for this pair
      </div>
    );
  }

  const data = points.map((point) => ({
    t: formatTime(point.time_ms),
    bps: point.bps,
  }));

  return (
    <ResponsiveContainer width="100%" height={220}>
      <LineChart data={data}>
        <CartesianGrid strokeDasharray="3 3" stroke="#334155" />
        <XAxis dataKey="t" stroke="#94a3b8" tick={{ fontSize: 11 }} />
        <YAxis
          domain={["auto", "auto"]}
          stroke="#94a3b8"
          tick={{ fontSize: 11 }}
          tickFormatter={(v: number) => v.toFixed(1)}
        />
        <Tooltip
          contentStyle={{
            background: "#1e293b",
            border: "1px solid #334155",
            borderRadius: 6,
            fontSize: 12,
          }}
          labelStyle={{ color: "#94a3b8" }}
          formatter={(v: number) => [`${v.toFixed(2)} bps`, "Spread"]}
        />
        {band && (
          <ReferenceArea
            y1={band.lower}
            y2={band.upper}
            fill="#a78bfa"
            fillOpacity={0.12}
            stroke="none"
            ifOverflow="extendDomain"
          />
        )}
        <ReferenceLine y={0} stroke="#64748b" strokeDasharray="4 4" />
        <Line
          type="monotone"
          dataKey="bps"
          name="Spread"
          stroke="#a78bfa"
          strokeWidth={2}
          dot={false}
          isAnimationActive={false}
        />
      </LineChart>
    </ResponsiveContainer>
  );
}
