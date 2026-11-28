import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { client } from '../api/client';
import { useCandleStream, useSeriesStream } from './useCandleStream';

vi.mock('../api/client', () => ({
  client: {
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
  close() { this.closed = true; }
  connect() { this.dispatchEvent(new Event('connected')); }
  candle(payload: unknown) {
    this.dispatchEvent(new MessageEvent('candle', { data: JSON.stringify(payload) }));
  }
  fail() { this.onerror?.(new Event('error')); }
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.spyOn(Math, 'random').mockReturnValue(0.5);
  vi.mocked(client.createStreamToken).mockClear();
  FakeEventSource.instances = [];
  vi.stubGlobal('EventSource', FakeEventSource);
});
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const emptyCandles: import('../types').Candle[] = [];

const flush = async () => {
  await act(async () => {
    await Promise.resolve();
  });
};

const renderStream = async () => {
  const rendered = renderHook(() => useCandleStream('BTCUSDT', '1m', emptyCandles));
  await flush();
  return rendered;
};

const renderSeries = async (symbols: string[], interval = '1h') => {
  const rendered = renderHook(() => useSeriesStream(symbols, interval));
  await flush();
  return rendered;
};

const candlePayload = (
  symbol: string,
  openTimeMs: number,
  close: number,
  interval = '1h',
) => ({
  symbol,
  interval,
  open_time_ms: openTimeMs,
  open: close,
  high: close,
  low: close,
  close,
  volume: 1,
});

describe('useCandleStream reconnect', () => {
  it('requests a tenant-bound token for the selected series', async () => {
    await renderStream();

    expect(client.createStreamToken).toHaveBeenCalledWith(['BTCUSDT'], '1m');
    expect(FakeEventSource.instances).toHaveLength(1);

    const url = new URL(FakeEventSource.instances[0].url, 'http://localhost');
    expect(url.pathname).toBe('/api/v1/candles/stream');
    expect(url.searchParams.get('token')).toBe('BTCUSDT.1m.token');
    expect(url.searchParams.get('symbols')).toBe('BTCUSDT');
    expect(url.searchParams.get('interval')).toBe('1m');
  });

  it('reconnects after the first one-second delay with a fresh token', async () => {
    const { result } = await renderStream();
    expect(FakeEventSource.instances).toHaveLength(1);
    act(() => FakeEventSource.instances[0].fail());
    expect(result.current.reconnects).toBe(1);
    expect(result.current.connected).toBe(false);
    act(() => vi.advanceTimersByTime(999));
    expect(FakeEventSource.instances).toHaveLength(1);
    act(() => vi.advanceTimersByTime(1));
    await flush();
    expect(FakeEventSource.instances).toHaveLength(2);
    expect(client.createStreamToken).toHaveBeenCalledTimes(2);
  });

  it('increases the delay exponentially and caps it at thirty seconds', async () => {
    await renderStream();
    const delays = [1000, 2000, 4000, 8000, 16000, 30000];
    for (const delay of delays) {
      const current = FakeEventSource.instances.at(-1)!;
      act(() => current.fail());
      act(() => vi.advanceTimersByTime(delay));
      await flush();
      expect(FakeEventSource.instances.length).toBeGreaterThan(delays.indexOf(delay) + 1);
    }
    expect(FakeEventSource.instances).toHaveLength(7);
  });

  it('resets backoff after a successful connected event', async () => {
    await renderStream();
    act(() => FakeEventSource.instances[0].fail());
    act(() => vi.advanceTimersByTime(1000));
    await flush();
    act(() => FakeEventSource.instances[1].connect());
    act(() => FakeEventSource.instances[1].fail());
    act(() => vi.advanceTimersByTime(999));
    expect(FakeEventSource.instances).toHaveLength(2);
    act(() => vi.advanceTimersByTime(1));
    await flush();
    expect(FakeEventSource.instances).toHaveLength(3);
  });

  it('cancels a scheduled reconnect on unmount', async () => {
    const { unmount } = await renderStream();
    act(() => FakeEventSource.instances[0].fail());
    unmount();
    act(() => vi.advanceTimersByTime(2000));
    await flush();
    expect(FakeEventSource.instances).toHaveLength(1);
    expect(FakeEventSource.instances[0].closed).toBe(true);
  });

  it('merges streamed candles with loaded history by open time', async () => {
    const historyCandles: import('../types').Candle[] = [
      { open_time_ms: 1000, open: 1, high: 1, low: 1, close: 1, volume: 1 },
      { open_time_ms: 2000, open: 2, high: 2, low: 2, close: 2, volume: 1 },
    ];
    const { result } = renderHook(() =>
      useCandleStream('BTCUSDT', '1m', historyCandles),
    );
    await flush();

    act(() => FakeEventSource.instances[0].candle(candlePayload('BTCUSDT', 2000, 5, '1m')));
    act(() => FakeEventSource.instances[0].candle(candlePayload('BTCUSDT', 3000, 3, '1m')));

    expect(result.current.candles.map((c) => c.open_time_ms)).toEqual([1000, 2000, 3000]);
    expect(result.current.candles[1].close).toBe(5);
  });
});

describe('useSeriesStream', () => {
  it('opens one connection for a symbol set', async () => {
    await renderSeries(['BTCUSDT', 'ETHUSDT', 'SOLUSDT']);

    expect(client.createStreamToken).toHaveBeenCalledWith(
      ['BTCUSDT', 'ETHUSDT', 'SOLUSDT'],
      '1h',
    );
    expect(FakeEventSource.instances).toHaveLength(1);

    const url = new URL(FakeEventSource.instances[0].url, 'http://localhost');
    expect(url.searchParams.get('symbols')).toBe('BTCUSDT,ETHUSDT,SOLUSDT');
    expect(url.searchParams.get('interval')).toBe('1h');
  });

  it('routes each candle to its own series and drops unrequested symbols', async () => {
    const { result } = await renderSeries(['BTCUSDT', 'ETHUSDT']);
    const source = FakeEventSource.instances[0];

    act(() => source.candle(candlePayload('BTCUSDT', 1000, 100)));
    act(() => source.candle(candlePayload('ETHUSDT', 1000, 10)));
    act(() => source.candle(candlePayload('SOLUSDT', 1000, 5)));

    expect(Object.keys(result.current.candles).sort()).toEqual(['BTCUSDT', 'ETHUSDT']);
    expect(result.current.candles.BTCUSDT).toHaveLength(1);
    expect(result.current.candles.BTCUSDT[0].close).toBe(100);
    expect(result.current.candles.ETHUSDT[0].close).toBe(10);
    expect(result.current.candles.SOLUSDT).toBeUndefined();
  });

  it('replaces an updated bar rather than appending it', async () => {
    const { result } = await renderSeries(['BTCUSDT']);
    const source = FakeEventSource.instances[0];

    act(() => source.candle(candlePayload('BTCUSDT', 1000, 100)));
    act(() => source.candle(candlePayload('BTCUSDT', 1000, 101)));
    act(() => source.candle(candlePayload('BTCUSDT', 2000, 102)));

    expect(result.current.candles.BTCUSDT).toHaveLength(2);
    expect(result.current.candles.BTCUSDT[0].close).toBe(101);
    expect(result.current.candles.BTCUSDT[1].close).toBe(102);
  });

  it('reconnects with the same set and a fresh token', async () => {
    await renderSeries(['BTCUSDT', 'ETHUSDT']);

    act(() => FakeEventSource.instances[0].fail());
    act(() => vi.advanceTimersByTime(1000));
    await flush();

    expect(FakeEventSource.instances).toHaveLength(2);
    expect(client.createStreamToken).toHaveBeenLastCalledWith(
      ['BTCUSDT', 'ETHUSDT'],
      '1h',
    );
    const url = new URL(FakeEventSource.instances[1].url, 'http://localhost');
    expect(url.searchParams.get('symbols')).toBe('BTCUSDT,ETHUSDT');
  });

  it('drops stale series when the symbol set changes', async () => {
    const { result, rerender } = renderHook(
      ({ symbols }: { symbols: string[] }) => useSeriesStream(symbols, '1h'),
      { initialProps: { symbols: ['BTCUSDT'] } },
    );
    await flush();
    act(() => FakeEventSource.instances[0].candle(candlePayload('BTCUSDT', 1000, 100)));
    expect(result.current.candles.BTCUSDT).toHaveLength(1);

    rerender({ symbols: ['ETHUSDT'] });
    await flush();

    expect(FakeEventSource.instances).toHaveLength(2);
    expect(FakeEventSource.instances[0].closed).toBe(true);
    expect(client.createStreamToken).toHaveBeenLastCalledWith(['ETHUSDT'], '1h');
    expect(result.current.candles.BTCUSDT).toBeUndefined();
  });

  it('opens no connection for an empty symbol set', async () => {
    await renderSeries([]);

    expect(client.createStreamToken).not.toHaveBeenCalled();
    expect(FakeEventSource.instances).toHaveLength(0);
  });
});
