import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { DepthSnapshot } from '../types';
import DepthHeatmap, { HEATMAP_COLUMNS, HEATMAP_ROWS } from './DepthHeatmap';

const snapshot = (overrides: Partial<DepthSnapshot> = {}): DepthSnapshot => ({
  ts_ms: 1_000,
  source: 'binance',
  bids: [{ price: 100, size: 2 }],
  asks: [{ price: 102, size: 1 }],
  imbalance: 0.3,
  ...overrides,
});

describe('DepthHeatmap', () => {
  it('shows an empty state without snapshots', () => {
    render(<DepthHeatmap snapshots={[]} />);

    expect(screen.getByText('No depth captured for this symbol yet.')).toBeInTheDocument();
  });

  it('colours bids and asks into their own price buckets', () => {
    render(<DepthHeatmap snapshots={[snapshot()]} />);

    const bid = screen.getByLabelText(/bid 2\.0000/);
    const ask = screen.getByLabelText(/ask 1\.0000/);
    expect(bid).toHaveAttribute('data-side', 'bid');
    expect(ask).toHaveAttribute('data-side', 'ask');
    expect(bid.getAttribute('data-bucket')).not.toBe(ask.getAttribute('data-bucket'));
  });

  it('raises intensity with resting size', () => {
    const small = snapshot({
      ts_ms: 1_000,
      bids: [{ price: 100, size: 1 }],
      asks: [{ price: 102, size: 5 }],
    });
    const large = snapshot({
      ts_ms: 2_000,
      bids: [{ price: 100, size: 10 }],
      asks: [{ price: 102, size: 1 }],
    });
    render(<DepthHeatmap snapshots={[small, large]} />);

    const cells = screen.getAllByLabelText(/bid/);
    const intensity = cells.map((cell) => Number(cell.getAttribute('data-intensity')));
    expect(Math.max(...intensity)).toBeGreaterThan(Math.min(...intensity));
  });

  it('keeps only the newest columns', () => {
    const many = Array.from({ length: HEATMAP_COLUMNS + 5 }, (_, index) =>
      snapshot({ ts_ms: index + 1 }),
    );
    render(<DepthHeatmap snapshots={many} />);

    expect(
      screen.getByText(`Showing the last ${HEATMAP_COLUMNS} of ${HEATMAP_COLUMNS + 5} snapshots.`),
    ).toBeInTheDocument();
  });

  it('skips snapshots with an empty or crossed book', () => {
    render(
      <DepthHeatmap
        snapshots={[
          snapshot({ ts_ms: 1_000, bids: [], asks: [{ price: 102, size: 1 }] }),
          snapshot({
            ts_ms: 2_000,
            bids: [{ price: 105, size: 1 }],
            asks: [{ price: 102, size: 1 }],
          }),
          snapshot({ ts_ms: 3_000 }),
        ]}
      />,
    );

    // Only the valid snapshot contributes a column.
    expect(screen.getByText('1 snapshot drawn.')).toBeInTheDocument();
  });

  it('never renders more than the row bound', () => {
    const wide = snapshot({
      bids: Array.from({ length: 50 }, (_, index) => ({
        price: 100 + index * 2,
        size: index + 1,
      })),
      asks: Array.from({ length: 50 }, (_, index) => ({
        price: 210 + index * 2,
        size: index + 1,
      })),
    });
    render(<DepthHeatmap snapshots={[wide]} />);

    const buckets = new Set(
      screen.getAllByLabelText(/^depth/).map((cell) => cell.getAttribute('data-bucket')),
    );
    expect(buckets.size).toBe(HEATMAP_ROWS);
  });
});
