import { describe, expect, it } from "vitest";
import { changeFill, squarify, type TreemapDatum } from "./treemap";

function datum(id: string, value: number, changePct: number | null = 1): TreemapDatum {
  return { id, label: id, value, changePct };
}

describe("squarify", () => {
  it("returns no rectangles for empty or non-positive weights", () => {
    expect(squarify([])).toEqual([]);
    expect(squarify([datum("a", 0), datum("b", -3)])).toEqual([]);
  });

  it("gives a single item the whole viewport", () => {
    const [rect] = squarify([datum("BTC", 10)], 1000, 500);
    expect(rect).toMatchObject({ x: 0, y: 0, width: 1000, height: 500 });
  });

  it("scales rectangle area to each value", () => {
    const rects = squarify([datum("a", 3), datum("b", 1)], 1000, 400);
    const area = (r: (typeof rects)[number]) => r.width * r.height;
    const totalArea = 1000 * 400;
    expect(area(rects[0]) / totalArea).toBeCloseTo(0.75, 5);
    expect(area(rects[1]) / totalArea).toBeCloseTo(0.25, 5);
  });

  it("tiles many items inside the viewport without overlap and conserves area", () => {
    const data = Array.from({ length: 24 }, (_, i) =>
      datum(`S${i}`, 1 + ((i * 37) % 100), (i % 7) - 3),
    );
    const W = 1200;
    const H = 600;
    const rects = squarify(data, W, H);

    expect(rects).toHaveLength(24);

    let areaSum = 0;
    for (const r of rects) {
      expect(r.x).toBeGreaterThanOrEqual(-1e-6);
      expect(r.y).toBeGreaterThanOrEqual(-1e-6);
      expect(r.x + r.width).toBeLessThanOrEqual(W + 1e-6);
      expect(r.y + r.height).toBeLessThanOrEqual(H + 1e-6);
      expect(r.width).toBeGreaterThan(0);
      expect(r.height).toBeGreaterThan(0);
      areaSum += r.width * r.height;
    }
    expect(areaSum).toBeCloseTo(W * H, 4);

    // Pairwise interiors must not overlap (shared edges have zero area).
    for (let i = 0; i < rects.length; i += 1) {
      for (let j = i + 1; j < rects.length; j += 1) {
        const a = rects[i];
        const b = rects[j];
        const overlapW = Math.max(0, Math.min(a.x + a.width, b.x + b.width) - Math.max(a.x, b.x));
        const overlapH = Math.max(0, Math.min(a.y + a.height, b.y + b.height) - Math.max(a.y, b.y));
        expect(overlapW * overlapH).toBeLessThan(1e-4);
      }
    }
  });

  it("is deterministic", () => {
    const data = [datum("a", 5), datum("b", 2), datum("c", 9), datum("d", 1)];
    expect(squarify(data, 800, 400)).toEqual(squarify(data, 800, 400));
  });
});

describe("changeFill", () => {
  it("uses neutral gray for missing changes", () => {
    expect(changeFill(null)).toBe("#374151");
    expect(changeFill(undefined)).toBe("#374151");
  });

  it("returns green for gains and red for losses", () => {
    expect(changeFill(5)).not.toBe(changeFill(-5));
    // Strong moves saturate to the endpoint colors.
    expect(changeFill(100).toLowerCase()).toBe("#10b981");
    expect(changeFill(-100).toLowerCase()).toBe("#ef4444");
  });
});
