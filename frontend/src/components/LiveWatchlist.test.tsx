import { act, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { client } from '../api/client';
import LiveWatchlist, { LIVE_SERIES_CAP } from './LiveWatchlist';

vi.mock('../api/client', () => ({
  client: {
    createStreamToken: vi.fn(async () => ({ token: 'stream-token', expires_in: 60 })),
  },
}));

class FakeEventSource extends EventTarget {
  static instances: FakeEventSource[] = [];
  onerror: ((event: Event) => void) | null = null;
  constructor(readonly url: string) {
    super();
    FakeEventSource.instances.push(this);
  }
  close() {}
  candle(payload: unknown) {
    this.dispatchEvent(new MessageEvent('candle', { data: JSON.stringify(payload) }));
  }
}

beforeEach(() => {
  vi.mocked(client.createStreamToken).mockClear();
  FakeEventSource.instances = [];
  vi.stubGlobal('EventSource', FakeEventSource);
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const flush = async () => {
  await act(async () => {
    await Promise.resolve();
  });
};

const candle = (symbol: string, openTimeMs: number, close: number) => ({
  symbol,
  interval: '1h',
  open_time_ms: openTimeMs,
  open: close,
  high: close,
  low: close,
  close,
  volume: 1,
});

describe('LiveWatchlist', () => {
  it('shows a seeded price and last-bar change before the first event', async () => {
    render(
      <LiveWatchlist
        symbols={['BTCUSDT', 'ETHUSDT']}
        seed={{ BTCUSDT: { closes: [100, 110] }, ETHUSDT: { closes: [10] } }}
        interval="1h"
      />,
    );
    await flush();

    expect(screen.getByText('BTCUSDT')).toBeTruthy();
    expect(screen.getByText('110.00')).toBeTruthy();
    expect(screen.getByText('+10.00%')).toBeTruthy();
    // A single known close has no previous bar to compare with.
    expect(screen.getByText('—')).toBeTruthy();
    expect(client.createStreamToken).toHaveBeenCalledWith(['BTCUSDT', 'ETHUSDT'], '1h');
    expect(FakeEventSource.instances).toHaveLength(1);
  });

  it('moves a row when the stream delivers a new close', async () => {
    render(
      <LiveWatchlist
        symbols={['BTCUSDT']}
        seed={{ BTCUSDT: { closes: [100, 110] } }}
        interval="1h"
      />,
    );
    await flush();

    act(() => FakeEventSource.instances[0].candle(candle('BTCUSDT', 7_200_000, 121)));

    expect(screen.getByText('121.00')).toBeTruthy();
    expect(screen.getByText('+10.00%')).toBeTruthy();
  });

  it('caps the subscription at the gateway limit and says what it left out', async () => {
    const symbols = Array.from({ length: LIVE_SERIES_CAP + 1 }, (_, i) => `SYM${i}`);

    render(<LiveWatchlist symbols={symbols} seed={{}} interval="1h" />);
    await flush();

    const requested = vi.mocked(client.createStreamToken).mock.calls[0][0];
    expect(requested).toHaveLength(LIVE_SERIES_CAP);
    expect(screen.getByText(/1 more symbol not shown \(limit 20\)/)).toBeTruthy();
  });

  it('handles an empty watchlist without opening a stream', async () => {
    render(<LiveWatchlist symbols={[]} seed={{}} interval="1h" />);
    await flush();

    expect(screen.getByText('No symbols tracked yet.')).toBeTruthy();
    expect(FakeEventSource.instances).toHaveLength(0);
  });
});
