/**
 * Squarified treemap layout (Bruls–Huizing–van Wijk) plus change coloring.
 *
 * The layout is pure and deterministic: given weighted items and a viewport it
 * returns one rectangle per positive-weight item. Areas are proportional to
 * values; the algorithm keeps rectangles as close to square as possible.
 */

export interface TreemapDatum {
  id: string;
  label: string;
  /** Area weight; non-positive items are dropped. */
  value: number;
  /** 24h change in percent, used for coloring. */
  changePct?: number | null;
}

export interface TreemapRect extends TreemapDatum {
  x: number;
  y: number;
  width: number;
  height: number;
}

interface LaidItem extends TreemapDatum {
  area: number;
}

interface Rect {
  x: number;
  y: number;
  width: number;
  height: number;
}

/** Worst aspect ratio for a row laid out along `sideLength`. */
function worstRatio(row: LaidItem[], sideLength: number): number {
  if (row.length === 0 || sideLength <= 0) return Number.POSITIVE_INFINITY;
  const sum = row.reduce((total, item) => total + item.area, 0);
  if (sum <= 0) return Number.POSITIVE_INFINITY;
  const areas = row.map((item) => item.area);
  const max = Math.max(...areas);
  const min = Math.min(...areas);
  return Math.max(
    (sideLength * sideLength * max) / (sum * sum),
    (sum * sum) / (sideLength * sideLength * min),
  );
}

/** Lay one row out inside the current rectangle, then shrink that rectangle. */
function layoutRow(row: LaidItem[], rect: Rect, out: TreemapRect[]): void {
  const rowArea = row.reduce((total, item) => total + item.area, 0);
  if (rowArea <= 0) return;

  if (rect.width >= rect.height) {
    // Vertical strip: fixed width, items stacked top-to-bottom.
    const stripWidth = rowArea / rect.height;
    let cursorY = rect.y;
    for (const item of row) {
      const height = item.area / stripWidth;
      out.push({
        id: item.id,
        label: item.label,
        value: item.value,
        changePct: item.changePct,
        x: rect.x,
        y: cursorY,
        width: stripWidth,
        height,
      });
      cursorY += height;
    }
    rect.x += stripWidth;
    rect.width = Math.max(0, rect.width - stripWidth);
  } else {
    // Horizontal strip: fixed height, items laid left-to-right.
    const stripHeight = rowArea / rect.width;
    let cursorX = rect.x;
    for (const item of row) {
      const width = item.area / stripHeight;
      out.push({
        id: item.id,
        label: item.label,
        value: item.value,
        changePct: item.changePct,
        x: cursorX,
        y: rect.y,
        width,
        height: stripHeight,
      });
      cursorX += width;
    }
    rect.y += stripHeight;
    rect.height = Math.max(0, rect.height - stripHeight);
  }
}

/**
 * Compute treemap rectangles in a `width` × `height` viewport.
 *
 * Returns an empty array when there are no positive weights. The sum of
 * rectangle areas equals the viewport area and rectangles tile it without
 * overlap (up to floating-point error).
 */
export function squarify(
  data: TreemapDatum[],
  width = 1000,
  height = 520,
): TreemapRect[] {
  if (width <= 0 || height <= 0) return [];
  const positive = data.filter(
    (item) => Number.isFinite(item.value) && item.value > 0,
  );
  if (positive.length === 0) return [];

  const total = positive.reduce((sum, item) => sum + item.value, 0);
  if (total <= 0) return [];

  const items: LaidItem[] = positive.map((item) => ({
    ...item,
    area: (item.value / total) * width * height,
  }));

  const rect: Rect = { x: 0, y: 0, width, height };
  const out: TreemapRect[] = [];
  let row: LaidItem[] = [];

  while (items.length > 0) {
    const side = Math.min(rect.width, rect.height);
    if (row.length === 0) {
      row.push(items.shift() as LaidItem);
    }
    const next = items[0];
    if (next && worstRatio(row, side) >= worstRatio([...row, next], side)) {
      row.push(items.shift() as LaidItem);
    } else {
      layoutRow(row, rect, out);
      row = [];
    }
  }
  if (row.length > 0) layoutRow(row, rect, out);

  return out;
}

function hexToRgb(hex: string): [number, number, number] {
  const normalized = hex.replace("#", "");
  return [
    parseInt(normalized.slice(0, 2), 16),
    parseInt(normalized.slice(2, 4), 16),
    parseInt(normalized.slice(4, 6), 16),
  ];
}

function mixHex(from: string, to: string, t: number): string {
  const a = hexToRgb(from);
  const b = hexToRgb(to);
  const channel = (index: number) =>
    Math.round(a[index] + (b[index] - a[index]) * t)
      .toString(16)
      .padStart(2, "0");
  return `#${channel(0)}${channel(1)}${channel(2)}`;
}

const NEUTRAL = "#1f2937"; // gray-800
const UP = "#10b981"; // emerald-500
const DOWN = "#ef4444"; // red-500
/** A |change| of roughly 8% saturates the tile color. */
const FULL_SCALE_PCT = 8;

/** Map a percent change to a dark-to-strong green/red fill. */
export function changeFill(changePct: number | null | undefined): string {
  if (changePct == null || !Number.isFinite(changePct)) return "#374151"; // gray-700
  const intensity = 0.25 + 0.75 * Math.min(1, Math.abs(changePct) / FULL_SCALE_PCT);
  return mixHex(NEUTRAL, changePct >= 0 ? UP : DOWN, intensity);
}
