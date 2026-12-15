import { render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import MtfAlignmentPanel from './MtfAlignmentPanel';
import type { MtfAlignmentReport, MtfIntervalScore } from '../types';

const { getMtfAlignment } = vi.hoisted(() => ({ getMtfAlignment: vi.fn() }));

vi.mock('../api/client', () => ({ client: { getMtfAlignment } }));

function row(overrides: Partial<MtfIntervalScore> = {}): MtfIntervalScore {
  return {
    interval: '1h',
    bars: 200,
    close: 101,
    ema_fast: 100.5,
    ema_slow: 99.5,
    rsi: 62.1,
    atr_pct: 1.2,
    trend: 'up',
    momentum: 'bullish',
    score: 0.6,
    ...overrides,
  };
}

function report(overrides: Partial<MtfAlignmentReport> = {}): MtfAlignmentReport {
  return {
    symbol: 'BTCUSDT',
    bars: 200,
    intervals: [
      row({ interval: '5m', rsi: 58, trend: 'up', momentum: 'bullish', score: 0.4 }),
      row({ interval: '1h' }),
      row({
        interval: '1d',
        rsi: 41.2,
        trend: 'down',
        momentum: 'bearish',
        score: -0.4,
      }),
    ],
    consensus: { score: 0.2, label: 'bullish', aligned: 2, total: 3 },
    ...overrides,
  };
}

beforeEach(() => {
  getMtfAlignment.mockReset().mockResolvedValue(report());
});

describe('MtfAlignmentPanel', () => {
  it('reads the symbol and renders one row per timeframe', async () => {
    render(<MtfAlignmentPanel symbol="BTCUSDT" />);

    await screen.findByText(/MTF Alignment — BTCUSDT/);
    expect(getMtfAlignment).toHaveBeenCalledWith('BTCUSDT');
    expect(screen.getAllByTestId('mtf-row')).toHaveLength(3);
    expect(screen.getByText('1h')).toBeInTheDocument();
    expect(screen.getByText(/RSI 62\.1/)).toBeInTheDocument();
  });

  it('summarizes the weighted consensus', async () => {
    render(<MtfAlignmentPanel symbol="BTCUSDT" />);

    const badge = await screen.findByTestId('mtf-consensus');
    expect(badge).toHaveTextContent('Bullish');
    expect(screen.getByText(/\+0\.20/)).toBeInTheDocument();
    expect(screen.getByText(/2 of 3 aligned/)).toBeInTheDocument();
  });

  it('surfaces a failed read', async () => {
    getMtfAlignment.mockRejectedValue(new Error('query-service unavailable'));
    render(<MtfAlignmentPanel symbol="BTCUSDT" />);

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'query-service unavailable',
    );
  });

  it('re-reads when the symbol changes', async () => {
    const { rerender } = render(<MtfAlignmentPanel symbol="BTCUSDT" />);
    await waitFor(() => expect(getMtfAlignment).toHaveBeenCalledTimes(1));

    rerender(<MtfAlignmentPanel symbol="ETHUSDT" />);

    await waitFor(() => expect(getMtfAlignment).toHaveBeenCalledWith('ETHUSDT'));
  });
});
