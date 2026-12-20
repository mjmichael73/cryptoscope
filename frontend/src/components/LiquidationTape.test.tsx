import { render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { Liquidation } from '../types';
import LiquidationTape from './LiquidationTape';

const { getLiquidations } = vi.hoisted(() => ({ getLiquidations: vi.fn() }));
vi.mock('../api/client', () => ({ client: { getLiquidations } }));

const row = (overrides: Partial<Liquidation> = {}): Liquidation => ({
  symbol: 'BTCUSDT',
  ts_ms: 1_700_000_000_000,
  source: 'binance',
  side: 'long',
  price: 50_000,
  size: 0.5,
  ...overrides,
});

beforeEach(() => {
  getLiquidations.mockReset().mockResolvedValue({
    symbol: 'BTCUSDT',
    liquidations: [
      row({ ts_ms: 1_000, side: 'long' }),
      row({ ts_ms: 2_000, side: 'short', price: 50_100 }),
    ],
  });
});

describe('LiquidationTape', () => {
  it('requests the symbol and shows the newest forced order first', async () => {
    render(<LiquidationTape symbol="BTCUSDT" />);

    const list = await screen.findByRole('list', { name: 'Recent liquidations' });
    expect(getLiquidations).toHaveBeenCalledWith('BTCUSDT', expect.any(Number));
    const items = within(list).getAllByRole('listitem');
    expect(items).toHaveLength(2);
    // The API is oldest-first; the tape reads newest-first.
    expect(items[0]).toHaveTextContent('Short');
    expect(items[1]).toHaveTextContent('Long');
  });

  it('shows an empty state when nothing was captured', async () => {
    getLiquidations.mockResolvedValue({ symbol: 'BTCUSDT', liquidations: [] });
    render(<LiquidationTape symbol="BTCUSDT" />);

    expect(
      await screen.findByText('No forced orders captured for this symbol yet.'),
    ).toBeInTheDocument();
  });

  it('reports a read failure', async () => {
    getLiquidations.mockRejectedValue(new Error('gateway down'));
    render(<LiquidationTape symbol="BTCUSDT" />);

    expect(await screen.findByText('gateway down')).toBeInTheDocument();
  });
});
