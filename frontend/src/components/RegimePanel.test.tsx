import { render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import RegimePanel, { regimeLabel } from './RegimePanel';
import type { RegimeReport } from '../types';

const { getRegime } = vi.hoisted(() => ({ getRegime: vi.fn() }));

vi.mock('../api/client', () => ({ client: { getRegime } }));

function report(overrides: Partial<RegimeReport> = {}): RegimeReport {
  return {
    symbol: 'BTCUSDT',
    interval: '1h',
    from_ms: 0,
    to_ms: 100,
    bars: 120,
    window: 20,
    efficiency: 0.45,
    current: 'trend_up',
    current_segment: {
      regime: 'trend_up',
      start_ms: 60,
      end_ms: 100,
      bars: 40,
      change_pct: 1.5,
    },
    segments: [
      { regime: 'range', start_ms: 0, end_ms: 50, bars: 50, change_pct: 0.1 },
      { regime: 'trend_up', start_ms: 60, end_ms: 100, bars: 40, change_pct: 3.2 },
    ],
    distribution: [
      { regime: 'trend_up', bars: 40, share_pct: 33.3, avg_segment_bars: 40 },
      { regime: 'trend_down', bars: 0, share_pct: 0, avg_segment_bars: 0 },
      { regime: 'range', bars: 80, share_pct: 66.7, avg_segment_bars: 80 },
      { regime: 'volatile', bars: 0, share_pct: 0, avg_segment_bars: 0 },
    ],
    ...overrides,
  };
}

beforeEach(() => {
  getRegime.mockReset().mockResolvedValue(report());
});

describe('RegimePanel', () => {
  it('reads the series and shows the current regime', async () => {
    render(<RegimePanel symbol="BTCUSDT" interval="1h" />);

    await screen.findByText(/Market Regime — BTCUSDT \(1h\)/);
    expect(getRegime).toHaveBeenCalledWith('BTCUSDT', '1h');
    expect(screen.getByTestId('regime-current')).toHaveTextContent('Trend up');
  });

  it('shows the distribution and the recent segments', async () => {
    render(<RegimePanel symbol="BTCUSDT" interval="1h" />);

    await screen.findByTestId('regime-current');
    const shares = screen.getAllByTestId('regime-share');
    expect(shares).toHaveLength(4);
    expect(shares[2]).toHaveTextContent('66.7%');
    expect(screen.getAllByTestId('regime-segment')).toHaveLength(2);
    expect(screen.getByText(/\+3\.20%/)).toBeInTheDocument();
  });

  it('says so when no bar has been classified yet', async () => {
    getRegime.mockResolvedValue(
      report({
        current: null,
        current_segment: null,
        segments: [],
        distribution: [],
      }),
    );
    render(<RegimePanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByText('No regime yet')).toBeInTheDocument();
  });

  it('surfaces a failed read', async () => {
    getRegime.mockRejectedValue(new Error('query-service unavailable'));
    render(<RegimePanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'query-service unavailable',
    );
  });

  it('re-reads when the interval changes', async () => {
    const { rerender } = render(<RegimePanel symbol="BTCUSDT" interval="1h" />);
    await waitFor(() => expect(getRegime).toHaveBeenCalledTimes(1));

    rerender(<RegimePanel symbol="BTCUSDT" interval="1d" />);

    await waitFor(() => expect(getRegime).toHaveBeenCalledWith('BTCUSDT', '1d'));
  });
});

describe('regime helpers', () => {
  it('humanizes every regime name', () => {
    expect(regimeLabel('trend_up')).toBe('Trend up');
    expect(regimeLabel('trend_down')).toBe('Trend down');
    expect(regimeLabel('range')).toBe('Range');
    expect(regimeLabel('volatile')).toBe('Volatile');
  });
});
