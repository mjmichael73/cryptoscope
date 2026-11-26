import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { client } from '../api/client';
import { useCandleStream } from './useCandleStream';

vi.mock('../api/client', () => ({
  client: {
    createStreamToken: vi.fn(async (symbol: string, interval: string) => ({
      token: `${symbol}.${interval}.token`,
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

describe('useCandleStream reconnect', () => {
  it('requests a tenant-bound token for the selected series', async () => {
    await renderStream();

    expect(client.createStreamToken).toHaveBeenCalledWith('BTCUSDT', '1m');
    expect(FakeEventSource.instances).toHaveLength(1);

    const url = new URL(FakeEventSource.instances[0].url, 'http://localhost');
    expect(url.pathname).toBe('/api/v1/candles/stream');
    expect(url.searchParams.get('token')).toBe('BTCUSDT.1m.token');
    expect(url.searchParams.get('symbol')).toBe('BTCUSDT');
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
});
