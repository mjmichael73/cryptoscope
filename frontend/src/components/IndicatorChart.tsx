import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { IndicatorPoint } from "../types";

export interface IndicatorChartSeries {
  key: string;
  label: string;
  color: string;
  points: IndicatorPoint[];
}

interface Props {
  series: IndicatorChartSeries[];
  height?: number;
}

function formatTime(ms: number): string {
  const d = new Date(ms);
  return `${d.getHours().toString().padStart(2, "0")}:${d.getMinutes().toString().padStart(2, "0")}`;
}

// Indicators start at different offsets (RSI needs a warm-up, MACD needs 26
// closes), so the pane is built from one row per timestamp and each line simply
// has no value before its own first point.
function mergeSeries(series: IndicatorChartSeries[]) {
  const rows = new Map<number, Record<string, string | number>>();
  for (const line of series) {
    for (const point of line.points) {
      const row = rows.get(point.time_ms) ?? { t: formatTime(point.time_ms) };
      row[line.key] = point.value;
      rows.set(point.time_ms, row);
    }
  }
  return [...rows.entries()].sort(([a], [b]) => a - b).map(([, row]) => row);
}

export default function IndicatorChart({ series, height = 180 }: Props) {
  const data = mergeSeries(series);

  if (data.length === 0) {
    return (
      <div className="flex h-44 items-center justify-center text-gray-500">
        No indicator data
      </div>
    );
  }

  return (
    <ResponsiveContainer width="100%" height={height}>
      <LineChart data={data}>
        <CartesianGrid strokeDasharray="3 3" stroke="#334155" />
        <XAxis dataKey="t" stroke="#94a3b8" tick={{ fontSize: 11 }} />
        <YAxis
          domain={["auto", "auto"]}
          stroke="#94a3b8"
          tick={{ fontSize: 11 }}
          tickFormatter={(v: number) => v.toFixed(2)}
        />
        <Tooltip
          contentStyle={{
            background: "#1e293b",
            border: "1px solid #334155",
            borderRadius: 6,
            fontSize: 12,
          }}
          labelStyle={{ color: "#94a3b8" }}
          formatter={(v: number) => v.toFixed(2)}
        />
        {series.map((line) => (
          <Line
            key={line.key}
            type="monotone"
            dataKey={line.key}
            name={line.label}
            stroke={line.color}
            strokeWidth={2}
            dot={false}
            connectNulls
            isAnimationActive={false}
          />
        ))}
      </LineChart>
    </ResponsiveContainer>
  );
}
