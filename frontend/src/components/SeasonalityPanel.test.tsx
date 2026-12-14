import { render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import SeasonalityPanel, { cellColor, cellTitle } from './SeasonalityPanel';
import type { SeasonCell, SeasonalityReport } from '../types';

const { getSeasonality } = vi.hoisted(() => ({ getSeasonality: vi.fn() }));

vi.mock('../api/client', () => ({ client: { getSeasonality } }));

function cell(weekday: number, hour: number, overrides: Partial<SeasonCell> = {}): SeasonCell {
  return {
    weekday,
    hour,
    samples: 0,
    mean_return_pct: null,
    median_return_pct: null,
    hit_rate_pct: null,
    ...overrides,
  };
}

function report(overrides: Partial<SeasonalityReport> = {}): SeasonalityReport {
  const cells = Array.from({ length: 168 }, (_, index) =>
    cell(Math.floor(index / 24), index % 24),
  );
  cells[0 * 24 + 9] = cell(0, 9, {
    samples: 4,
    mean_return_pct: 0.5,
    median_return_pct: 0.4,
    hit_rate_pct: 75,
  });
  cells[1 * 24 + 10] = cell(1, 10, {
    samples: 2,
    mean_return_pct: -0.4,
    median_return_pct: -0.3,
    hit_rate_pct: 50,
  });
  return {
    symbol: 'BTCUSDT',
    interval: '1h',
    from_ms: 0,
    to_ms: 0,
    bars: 100,
    returns: 6,
    hours: [],
    weekdays: [],
    cells,
    best_cell: cells[0 * 24 + 9],
    worst_cell: cells[1 * 24 + 10],
    ...overrides,
  };
}

beforeEach(() => {
  getSeasonality.mockReset().mockResolvedValue(report());
});

describe('SeasonalityPanel', () => {
  it('renders the full 7x24 grid and reads the series', async () => {
    render(<SeasonalityPanel symbol="BTCUSDT" interval="1h" />);

    await screen.findByText(/Seasonality — BTCUSDT/);
    expect(getSeasonality).toHaveBeenCalledWith('BTCUSDT', '1h');
    expect(screen.getAllByTestId('seasonality-cell')).toHaveLength(168);
    expect(screen.getByText(/6 returns over 100 bars/)).toBeInTheDocument();
  });

  it('names the best and worst buckets', async () => {
    render(<SeasonalityPanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByText('Best Mon 09:00 +0.50%')).toBeInTheDocument();
    expect(screen.getByText('Worst Tue 10:00 -0.40%')).toBeInTheDocument();
  });

  it('puts the bucket statistics in each cell tooltip', async () => {
    render(<SeasonalityPanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByTitle(/Mon 09:00 UTC · mean 0.500% · median 0.400% · 75% up · 4 samples/)).toBeInTheDocument();
    expect(screen.getByTitle('Wed 12:00 UTC · no samples')).toBeInTheDocument();
  });

  it('shows an empty extreme as a dash', async () => {
    getSeasonality.mockResolvedValue(report({ best_cell: null, worst_cell: null }));
    render(<SeasonalityPanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByText('Best —')).toBeInTheDocument();
    expect(screen.getByText('Worst —')).toBeInTheDocument();
  });

  it('surfaces a failed read', async () => {
    getSeasonality.mockRejectedValue(new Error('query-service unavailable'));
    render(<SeasonalityPanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByRole('alert')).toHaveTextContent('query-service unavailable');
  });

  it('re-reads when the series changes', async () => {
    const { rerender } = render(<SeasonalityPanel symbol="BTCUSDT" interval="1h" />);
    await waitFor(() => expect(getSeasonality).toHaveBeenCalledTimes(1));

    rerender(<SeasonalityPanel symbol="ETHUSDT" interval="5m" />);

    await waitFor(() => expect(getSeasonality).toHaveBeenCalledWith('ETHUSDT', '5m'));
  });
});

describe('seasonality helpers', () => {
  it('colours gains green, losses red, and empty buckets grey', () => {
    expect(cellColor(cell(0, 0), 1)).toBe('#1f2937');
    expect(cellColor(cell(0, 0, { samples: 1, mean_return_pct: 0.5 }), 1)).toMatch(/rgba\(34, 197, 94/);
    expect(cellColor(cell(0, 0, { samples: 1, mean_return_pct: -0.5 }), 1)).toMatch(/rgba\(239, 68, 68/);
  });

  it('scales intensity against the largest mean', () => {
    const strong = cellColor(cell(0, 0, { samples: 1, mean_return_pct: 1 }), 1);
    const weak = cellColor(cell(0, 0, { samples: 1, mean_return_pct: 0.1 }), 1);

    expect(strong).not.toBe(weak);
  });

  it('describes an empty bucket as having no samples', () => {
    expect(cellTitle(cell(6, 23))).toBe('Sun 23:00 UTC · no samples');
  });
});
