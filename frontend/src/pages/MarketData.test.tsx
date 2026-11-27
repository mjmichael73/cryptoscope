import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import MarketData from './MarketData';

const { listSymbols, getCandles, getIndicators } = vi.hoisted(() => ({
  listSymbols: vi.fn(),
  getCandles: vi.fn(),
  getIndicators: vi.fn(),
}));

vi.mock('../api/client', () => ({
  client: { listSymbols, getCandles, getIndicators },
}));

vi.mock('../hooks/useCandleStream', () => ({
  useCandleStream: () => ({ candles: [], connected: false, reconnects: 0 }),
  downloadBlob: vi.fn(),
}));

// Charts need layout measurements; record the series each one receives.
vi.mock('../components/CandleChart', () => ({
  default: ({ overlays }: { overlays?: unknown[] }) => (
    <div data-testid="candle-chart" data-overlays={String(overlays?.length ?? 0)} />
  ),
}));

vi.mock('../components/IndicatorChart', () => ({
  default: ({ series }: { series: unknown[] }) => (
    <div data-testid="indicator-chart" data-series={String(series.length)} />
  ),
}));

beforeEach(() => {
  listSymbols.mockReset().mockResolvedValue({ symbols: ['BTCUSDT'] });
  getCandles.mockReset().mockResolvedValue({ candles: [] });
  getIndicators.mockReset().mockResolvedValue({ series: {} });
});

describe('MarketData page', () => {
  it('fetches every indicator in a single batched request', async () => {
    render(<MarketData />);

    expect(await screen.findByText(/Indicators — BTCUSDT/)).toBeInTheDocument();
    expect(getIndicators).toHaveBeenCalledTimes(1);
    const [symbol, types, interval, period] = getIndicators.mock.calls[0];
    expect(symbol).toBe('BTCUSDT');
    expect(types).toHaveLength(18);
    expect(types).toContain('macd_histogram');
    expect(types).toContain('bb_upper');
    expect(interval).toBe('1m');
    expect(period).toBe(14);
  });

  it('draws price overlays on the candles and the rest in grouped panes', async () => {
    getIndicators.mockResolvedValue({
      series: {
        sma: [{ time_ms: 1, value: 100 }],
        ema: [{ time_ms: 1, value: 101 }],
        rsi: [{ time_ms: 1, value: 55 }],
        macd: [{ time_ms: 1, value: 1 }],
      },
    });
    render(<MarketData />);

    const candles = await screen.findByTestId('candle-chart');
    expect(candles).toHaveAttribute('data-overlays', '2');
    expect(await screen.findByText(/Momentum — BTCUSDT/)).toBeInTheDocument();
    expect(screen.getByText(/^MACD — BTCUSDT/)).toBeInTheDocument();
    expect(screen.getAllByTestId('indicator-chart')).toHaveLength(2);
  });

  it('hides a series and its empty pane when toggled off', async () => {
    const user = userEvent.setup();
    getIndicators.mockResolvedValue({
      series: { rsi: [{ time_ms: 1, value: 55 }] },
    });
    render(<MarketData />);

    expect(await screen.findByText(/Momentum — BTCUSDT/)).toBeInTheDocument();
    await user.click(screen.getByRole('checkbox', { name: 'RSI' }));

    expect(screen.queryByText(/Momentum — BTCUSDT/)).not.toBeInTheDocument();
  });
});
