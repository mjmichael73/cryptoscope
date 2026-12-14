import { act, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { client } from '../api/client';
import DepthPanel, { DEPTH_LEVELS_SHOWN } from './DepthPanel';

vi.mock('../api/client', () => ({
  client: {
    getDepth: vi.fn(async () => ({ symbol: 'BTCUSDT', snapshots: [] })),
    createStreamToken: vi.fn(async (symbols: string[], interval: string) => ({
      token: `${symbols.join('+')}.${interval}.token`,
      expires_in: 60,
    })),
  },
}));

class FakeEventSource extends EventTarget {
  static instances: FakeEventSource[] = [];
  onerror: ((event: Event) => void) | null = null;
  closed = false;
  constructor(readonly url: string) {
    super();
    FakeEventSource.instances.push(this);
  }
  close() {
    this.closed = true;
  }
  connect() {
    this.dispatchEvent(new Event('connected'));
  }
  depth(payload: unknown) {
    this.dispatchEvent(new MessageEvent('depth', { data: JSON.stringify(payload) }));
  }
}

const snapshot = (tsMs: number, imbalance: number) => ({
  ts_ms: tsMs,
  source: 'binance',
  bids: [
    { price: 100, size: 2 },
    { price: 99, size: 1 },
  ],
  asks: [{ price: 101, size: 1 }],
  imbalance,
});

const flush = async () => {
  await act(async () => {
    await Promise.resolve();
  });
};

beforeEach(() => {
  FakeEventSource.instances = [];
  vi.stubGlobal('EventSource', FakeEventSource);
  vi.mocked(client.getDepth)
    .mockReset()
    .mockResolvedValue({ symbol: 'BTCUSDT', snapshots: [] });
  vi.mocked(client.createStreamToken).mockClear();
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe('DepthPanel', () => {
  it('renders the latest book and requests depth history for the symbol', async () => {
    vi.mocked(client.getDepth).mockResolvedValue({
      symbol: 'BTCUSDT',
      snapshots: [snapshot(1000, 0.4), snapshot(2000, -0.2)],
    });
    render(<DepthPanel symbol="BTCUSDT" />);

    expect(await screen.findByText('Bids')).toBeInTheDocument();
    expect(screen.getByText('Asks')).toBeInTheDocument();
    expect(client.getDepth).toHaveBeenCalledWith('BTCUSDT', 120);
    // The newest snapshot drives the ladder: 2 bid levels, 1 ask level.
    expect(screen.getAllByText(/^9[9]|^100/).length).toBeGreaterThan(0);
    expect(screen.getAllByText('100.00').length).toBe(1);
    expect(screen.getByText(/imbalance/)).toBeInTheDocument();
  });

  it('caps each ladder at the displayed level count', async () => {
    const deep = snapshot(1000, 0);
    deep.bids = Array.from({ length: 12 }, (_, i) => ({ price: 100 - i, size: 1 }));
    deep.asks = Array.from({ length: 12 }, (_, i) => ({ price: 101 + i, size: 1 }));
    vi.mocked(client.getDepth).mockResolvedValue({ symbol: 'BTCUSDT', snapshots: [deep] });
    render(<DepthPanel symbol="BTCUSDT" />);

    await screen.findByText('Bids');
    // 8 shown bids: 100.00 down to 93.00; the 9th (92.00) is not drawn.
    expect(screen.getAllByText(/^\d+\.00$/).length).toBe(DEPTH_LEVELS_SHOWN * 2);
    expect(screen.queryByText('92.00')).not.toBeInTheDocument();
  });

  it('shows an empty state when nothing is captured', async () => {
    render(<DepthPanel symbol="ETHUSDT" />);
    expect(
      await screen.findByText('No depth captured for this symbol yet.'),
    ).toBeInTheDocument();
  });

  it('reports a fetch failure', async () => {
    vi.mocked(client.getDepth).mockRejectedValue(new Error('gateway down'));
    render(<DepthPanel symbol="BTCUSDT" />);
    expect(await screen.findByText('gateway down')).toBeInTheDocument();
  });

  it('appends live depth events from the SSE stream', async () => {
    render(<DepthPanel symbol="BTCUSDT" />);
    await flush();

    expect(client.createStreamToken).toHaveBeenCalledWith(['BTCUSDT'], '1m');
    const source = FakeEventSource.instances[0];
    expect(source.url).toContain('/v1/depth/stream');
    expect(source.url).toContain('symbol=BTCUSDT');

    act(() => {
      source.connect();
      source.depth({
        symbol: 'BTCUSDT',
        ts_ms: 3000,
        source: 'coinbase',
        bids: [{ price: 55, size: 3 }],
        asks: [{ price: 56, size: 1 }],
        imbalance: 0.5,
      });
    });

    expect(screen.getByLabelText('live')).toBeInTheDocument();
    expect(await screen.findByText('55.00')).toBeInTheDocument();
    expect(screen.getByText('56.00')).toBeInTheDocument();
  });

  it('ignores depth events for another symbol', async () => {
    render(<DepthPanel symbol="BTCUSDT" />);
    await flush();

    act(() => {
      FakeEventSource.instances[0].depth({
        symbol: 'ETHUSDT',
        ts_ms: 3000,
        source: 'binance',
        bids: [{ price: 55, size: 3 }],
        asks: [{ price: 56, size: 1 }],
        imbalance: 0.5,
      });
    });

    expect(screen.queryByText('55.00')).not.toBeInTheDocument();
  });
});
