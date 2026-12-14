import { render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { client } from '../api/client';
import OrderFlowPanel from './OrderFlowPanel';

vi.mock('../api/client', () => ({
  client: { getOrderFlow: vi.fn() },
}));

const row = (ts: number, delta: number, divergence: 'bullish' | 'bearish' | null = null) => ({
  open_time_ms: ts,
  close: 100,
  volume: 10,
  buy_volume: 5 + delta / 2,
  sell_volume: 5 - delta / 2,
  delta,
  cumulative_delta: delta,
  buy_ratio: 0.5,
  divergence,
});

beforeEach(() => {
  vi.mocked(client.getOrderFlow).mockReset();
});
afterEach(() => {
  vi.restoreAllMocks();
});

describe('OrderFlowPanel', () => {
  it('renders the summary and the delta strip', async () => {
    vi.mocked(client.getOrderFlow).mockResolvedValue({
      symbol: 'BTCUSDT',
      total_delta: 12,
      buy_volume: 30,
      sell_volume: 18,
      bullish_divergences: 1,
      bearish_divergences: 2,
      rows: [row(1000, 6, 'bullish'), row(2000, 6)],
    });
    render(<OrderFlowPanel symbol="BTCUSDT" interval="1m" />);

    expect(await screen.findByText(/total delta/)).toBeInTheDocument();
    expect(client.getOrderFlow).toHaveBeenCalledWith('BTCUSDT', '1m');
    expect(screen.getByRole('img', { name: /taker delta/i })).toBeInTheDocument();
    expect(screen.getByText(/1 bullish/)).toBeInTheDocument();
    expect(screen.getByText(/2 bearish/)).toBeInTheDocument();
    expect(screen.getByText(/CVD/)).toBeInTheDocument();
  });

  it('shows an empty state for a range without candles', async () => {
    vi.mocked(client.getOrderFlow).mockResolvedValue({
      symbol: 'BTCUSDT',
      total_delta: 0,
      buy_volume: 0,
      sell_volume: 0,
      bullish_divergences: 0,
      bearish_divergences: 0,
      rows: [],
    });
    render(<OrderFlowPanel symbol="BTCUSDT" interval="1h" />);
    expect(await screen.findByText('No candles in this range.')).toBeInTheDocument();
  });

  it('reports a fetch failure', async () => {
    vi.mocked(client.getOrderFlow).mockRejectedValue(new Error('query down'));
    render(<OrderFlowPanel symbol="BTCUSDT" interval="1m" />);
    expect(await screen.findByText('query down')).toBeInTheDocument();
  });
});
