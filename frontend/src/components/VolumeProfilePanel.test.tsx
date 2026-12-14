import { render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { client } from '../api/client';
import type { VolumeProfile } from '../types';
import VolumeProfilePanel, { PROFILE_WINDOW_MS } from './VolumeProfilePanel';

vi.mock('../api/client', () => ({
  client: {
    getVolumeProfile: vi.fn(async () => ({
      symbol: 'BTCUSDT',
      interval: '1m',
      from_ms: 0,
      to_ms: 0,
      bins: [],
      poc: null,
      value_area_low: null,
      value_area_high: null,
      total_volume: 0,
      buy_volume: 0,
      sell_volume: 0,
    })),
  },
}));

const profile = (overrides: Partial<VolumeProfile> = {}): VolumeProfile => ({
  symbol: 'BTCUSDT',
  interval: '1m',
  from_ms: 0,
  to_ms: 1000,
  bins: [
    { price_low: 100, price_high: 101, volume: 10, buy_volume: 4, sell_volume: 6 },
    { price_low: 101, price_high: 102, volume: 20, buy_volume: 8, sell_volume: 12 },
    { price_low: 102, price_high: 103, volume: 5, buy_volume: 0, sell_volume: 5 },
  ],
  poc: 101.5,
  value_area_low: 100,
  value_area_high: 102,
  total_volume: 35,
  buy_volume: 12,
  sell_volume: 23,
  ...overrides,
});

beforeEach(() => {
  vi.mocked(client.getVolumeProfile)
    .mockReset()
    .mockResolvedValue(profile());
});
afterEach(() => {
  vi.restoreAllMocks();
});

describe('VolumeProfilePanel', () => {
  it('requests a bounded window for the symbol and interval', async () => {
    render(<VolumeProfilePanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByText(/POC 101.50/)).toBeInTheDocument();
    const call = vi.mocked(client.getVolumeProfile).mock.calls[0];
    expect(call[0]).toBe('BTCUSDT');
    expect(call[1]).toBe('1h');
    // from_ms is the window start, so it must be a finite timestamp in the past.
    expect(call[2]).toBeLessThan(Date.now());
    expect(Date.now() - Number(call[2])).toBeGreaterThanOrEqual(PROFILE_WINDOW_MS['1h'] - 1000);
  });

  it('labels the point of control and the value area', async () => {
    render(<VolumeProfilePanel symbol="BTCUSDT" interval="1m" />);

    expect(await screen.findByText(/POC 101.50/)).toBeInTheDocument();
    expect(screen.getByText(/VA 100.00–102.00/)).toBeInTheDocument();
    // The POC bin is labelled once, in the busiest row.
    expect(screen.getAllByText('POC')).toHaveLength(1);
  });

  it('shows an empty state when nothing traded', async () => {
    vi.mocked(client.getVolumeProfile).mockResolvedValue(
      profile({ bins: [], poc: null, value_area_low: null, value_area_high: null, total_volume: 0 }),
    );
    render(<VolumeProfilePanel symbol="ETHUSDT" interval="1m" />);

    expect(
      await screen.findByText('No traded volume in this window.'),
    ).toBeInTheDocument();
  });

  it('reports a fetch failure', async () => {
    vi.mocked(client.getVolumeProfile).mockRejectedValue(new Error('gateway down'));
    render(<VolumeProfilePanel symbol="BTCUSDT" interval="1m" />);

    expect(await screen.findByText('gateway down')).toBeInTheDocument();
  });
});
