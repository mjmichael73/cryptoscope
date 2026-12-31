import { useEffect, useMemo, useState } from "react";
import { client } from "../api/client";
import type { VolumeLeaderRow } from "../types";
import { changeFill, squarify, type TreemapDatum } from "../lib/treemap";

const VIEW_WIDTH = 1000;
const VIEW_HEIGHT = 520;
const LIMIT = 40;

/**
 * Market-map treemap: tiles sized by traded volume and colored by window
 * change. It is a presentation of the existing `/v1/volume-leaders` read, so
 * it adds no backend contract. Renders nothing when the read is unavailable.
 */
export default function MarketTreemap() {
  const [rows, setRows] = useState<VolumeLeaderRow[] | null>(null);
  const [selected, setSelected] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    const fetchLeaders = client.getVolumeLeaders;
    if (typeof fetchLeaders !== "function") {
      return;
    }
    fetchLeaders("1h", 1, LIMIT)
      .then((result) => {
        if (cancelled) return;
        setRows(result.rows);
        setSelected(result.rows[0]?.symbol ?? null);
      })
      .catch(() => {
        if (!cancelled) setRows([]);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const data: TreemapDatum[] = useMemo(
    () =>
      (rows ?? []).map((row) => ({
        id: row.symbol,
        label: row.symbol,
        value: Number.isFinite(row.volume) && row.volume > 0 ? row.volume : 1e-9,
        changePct: row.change_pct,
      })),
    [rows],
  );

  const rects = useMemo(() => squarify(data, VIEW_WIDTH, VIEW_HEIGHT), [data]);

  if (!rows || rows.length === 0 || rects.length === 0) {
    return null;
  }

  const selectedRow = rows.find((row) => row.symbol === selected) ?? rows[0];
  const selectedChange = selectedRow.change_pct;

  return (
    <section
      aria-label="Market map"
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">Market map</h3>
        <span className="text-xs text-gray-500">
          Sized by volume · colored by 24h change · click a tile for details
        </span>
      </div>

      <svg
        viewBox={`0 0 ${VIEW_WIDTH} ${VIEW_HEIGHT}`}
        className="h-auto w-full rounded-lg"
        role="group"
        aria-label="Treemap of tracked symbols sized by volume and colored by change"
      >
        {rects.map((rect) => {
          const isSelected = selectedRow.symbol === rect.id;
          const showLabel = rect.width > 68 && rect.height > 34;
          const showChange = rect.width > 68 && rect.height > 54;
          const change = rect.changePct;
          return (
            <g
              key={rect.id}
              role="button"
              tabIndex={0}
              aria-label={`${rect.label}${change == null ? "" : `, ${change >= 0 ? "+" : ""}${change.toFixed(2)}%`}`}
              className="cursor-pointer outline-none"
              onClick={() => setSelected(rect.id)}
              onKeyDown={(event) => {
                if (event.key === "Enter" || event.key === " ") {
                  event.preventDefault();
                  setSelected(rect.id);
                }
              }}
            >
              <rect
                x={rect.x}
                y={rect.y}
                width={rect.width}
                height={rect.height}
                rx={5}
                fill={changeFill(change)}
                stroke={isSelected ? "#ddd6fe" : "#0b0f19"}
                strokeWidth={isSelected ? 3 : 2}
              />
              {showLabel && (
                <text
                  x={rect.x + 12}
                  y={rect.y + 24}
                  fontSize={19}
                  fontWeight={700}
                  fill="#ffffff"
                  style={{ pointerEvents: "none" }}
                >
                  {rect.label}
                </text>
              )}
              {showChange && (
                <text
                  x={rect.x + 12}
                  y={rect.y + 44}
                  fontSize={14}
                  fill="rgba(255,255,255,0.88)"
                  style={{ pointerEvents: "none" }}
                >
                  {change == null
                    ? "—"
                    : `${change >= 0 ? "+" : ""}${change.toFixed(2)}%`}
                </text>
              )}
              <title>
                {`${rect.label}: ${change == null ? "n/a" : `${change.toFixed(2)}%`}`}
              </title>
            </g>
          );
        })}
      </svg>

      <div
        data-testid="treemap-detail"
        className="mt-3 flex flex-wrap items-center gap-x-6 gap-y-1 text-xs"
      >
        <span className="font-mono text-sm font-semibold text-gray-100">
          {selectedRow.symbol}
        </span>
        <span className="text-gray-500">
          Price{" "}
          <span className="font-mono text-gray-200">{selectedRow.close.toFixed(2)}</span>
        </span>
        <span className="text-gray-500">
          24h{" "}
          <span
            className={`font-mono ${
              selectedChange == null
                ? "text-gray-300"
                : selectedChange >= 0
                  ? "text-emerald-400"
                  : "text-rose-400"
            }`}
          >
            {selectedChange == null
              ? "—"
              : `${selectedChange >= 0 ? "+" : ""}${selectedChange.toFixed(2)}%`}
          </span>
        </span>
        <span className="text-gray-500">
          Volume{" "}
          <span className="font-mono text-gray-200">
            {selectedRow.volume.toLocaleString(undefined, { maximumFractionDigits: 0 })}
          </span>
        </span>
      </div>
    </section>
  );
}
