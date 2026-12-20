import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import LiquidationHeatmap, { HEATMAP_ROWS } from './LiquidationHeatmap';

const { getLiquidationHeatmap } = vi.hoisted(() => ({
  getLiquidationHeatmap: vi.fn(),
}));

vi.mock('../api/client', () => ({ client: { getLiquidationHeatmap } }));

const grid = {
  symbol: 'BTCUSDT',
  from_ms: 1_700_000_000_000,
  to_ms: 1_700_000_120_000,
  price_min: 100,
  price_max: 200,
  price_buckets: 2,
  time_buckets: 3,
  max_notional: 500,
  cells: [
    {
      price_bucket: 1,
      time_bucket: 2,
      long_notional: 500,
      short_notional: 0,
      notional: 500,
      count: 1,
    },
  ],
};

beforeEach(() => {
  getLiquidationHeatmap.mockReset().mockResolvedValue(grid);
});

describe('LiquidationHeatmap', () => {
  it('reads the newest rows and draws one cell per bucket', async () => {
    render(<LiquidationHeatmap symbol="BTCUSDT" />);

    expect(
      await screen.findByLabelText('Liquidation heatmap grid for BTCUSDT'),
    ).toBeInTheDocument();
    expect(getLiquidationHeatmap).toHaveBeenCalledWith('BTCUSDT', HEATMAP_ROWS);
    expect(screen.getAllByTestId('heatmap-cell')).toHaveLength(6);
    expect(screen.getByText('200.00')).toBeInTheDocument();
    expect(screen.getByText('100.00')).toBeInTheDocument();
  });

  it('shows the empty state when no forced orders exist', async () => {
    getLiquidationHeatmap.mockResolvedValue({
      ...grid,
      max_notional: 0,
      cells: [],
    });

    render(<LiquidationHeatmap symbol="BTCUSDT" />);

    expect(
      await screen.findByText('No forced orders captured for this symbol yet.'),
    ).toBeInTheDocument();
    expect(screen.queryByTestId('heatmap-cell')).not.toBeInTheDocument();
  });

  it('reports a failed read', async () => {
    getLiquidationHeatmap.mockRejectedValue(new Error('gateway down'));

    render(<LiquidationHeatmap symbol="BTCUSDT" />);

    expect(await screen.findByText('gateway down')).toBeInTheDocument();
  });
});
