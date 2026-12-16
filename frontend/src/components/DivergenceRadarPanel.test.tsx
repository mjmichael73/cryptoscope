import { render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import DivergenceRadarPanel, { directionTone, kindLabel } from './DivergenceRadarPanel';
import type { DivergenceRadarReport, DivergenceRow } from '../types';

const { getDivergences } = vi.hoisted(() => ({ getDivergences: vi.fn() }));

vi.mock('../api/client', () => ({ client: { getDivergences } }));

function row(overrides: Partial<DivergenceRow> = {}): DivergenceRow {
  return {
    symbol: 'BTCUSDT',
    kind: 'bullish_regular',
    direction: 'bullish',
    time_ms: 1_700_000_000_000,
    price: 101.5,
    rsi: 28.4,
    price_delta: -2.5,
    rsi_delta: 6.2,
    strength: 41.3,
    bars_ago: 2,
    ...overrides,
  };
}

function report(overrides: Partial<DivergenceRadarReport> = {}): DivergenceRadarReport {
  return {
    interval: '1h',
    from_ms: 0,
    to_ms: 0,
    scanned: 3,
    bullish: 1,
    bearish: 1,
    rows: [
      row(),
      row({
        symbol: 'ETHUSDT',
        kind: 'bearish_hidden',
        direction: 'bearish',
        rsi: 71.2,
        strength: 22.8,
        bars_ago: 5,
      }),
    ],
    ...overrides,
  };
}

beforeEach(() => {
  getDivergences.mockReset().mockResolvedValue(report());
});

describe('DivergenceRadarPanel', () => {
  it('reads the radar and counts each direction', async () => {
    render(<DivergenceRadarPanel interval="1h" />);

    await screen.findByText(/Divergence Radar/);
    expect(getDivergences).toHaveBeenCalledWith('1h');
    expect(screen.getByTestId('radar-bullish')).toHaveTextContent('1 bullish');
    expect(screen.getByTestId('radar-bearish')).toHaveTextContent('1 bearish');
  });

  it('ranks rows with their kind, strength, and age', async () => {
    render(<DivergenceRadarPanel interval="1h" />);

    await screen.findByText(/Divergence Radar/);
    const rows = screen.getAllByTestId('radar-row');
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent('BTCUSDT');
    expect(rows[0]).toHaveTextContent('Bullish regular');
    expect(rows[0]).toHaveTextContent('41.3');
    expect(rows[0]).toHaveTextContent('2 bars ago');
  });

  it('says so when nothing is diverging', async () => {
    getDivergences.mockResolvedValue(
      report({ rows: [], bullish: 0, bearish: 0 }),
    );
    render(<DivergenceRadarPanel interval="1h" />);

    expect(
      await screen.findByText(/No confirmed divergence right now/),
    ).toBeInTheDocument();
  });

  it('surfaces a failed read', async () => {
    getDivergences.mockRejectedValue(new Error('query-service unavailable'));
    render(<DivergenceRadarPanel interval="1h" />);

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'query-service unavailable',
    );
  });

  it('re-reads when the interval changes', async () => {
    const { rerender } = render(<DivergenceRadarPanel interval="1h" />);
    await waitFor(() => expect(getDivergences).toHaveBeenCalledTimes(1));

    rerender(<DivergenceRadarPanel interval="5m" />);

    await waitFor(() => expect(getDivergences).toHaveBeenCalledWith('5m'));
  });
});

describe('radar helpers', () => {
  it('humanizes the divergence vocabulary', () => {
    expect(kindLabel('bullish_regular')).toBe('Bullish regular');
    expect(kindLabel('bearish_hidden')).toBe('Bearish hidden');
  });

  it('tones bullish and bearish rows apart', () => {
    expect(directionTone('bullish')).toContain('green');
    expect(directionTone('bearish')).toContain('red');
  });
});
