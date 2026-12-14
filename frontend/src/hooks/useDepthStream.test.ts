import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { client } from '../api/client';
import { useDepthStream } from './useDepthStream';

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
  fail() {
    this.onerror?.(new Event('error'));
  }
  depth(payload: unknown) {
    this.dispatchEvent(new MessageEvent('depth', { data: JSON.stringify(payload) }));
  }
}

const flush = async () => {
  await act(async () => {
    await Promise.resolve();
  });
};

beforeEach(() => {
  vi.useFakeTimers();
  vi.spyOn(Math, 'random').mockReturnValue(0.5);
  FakeEventSource.instances = [];
  vi.stubGlobal('EventSource', FakeEventSource);
  vi.mocked(client.getDepth)
    .mockReset()
    .mockResolvedValue({ symbol: 'BTCUSDT', snapshots: [] });
});
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe('useDepthStream', () => {
  it('seeds from REST history and merges streamed snapshots by timestamp', async () => {
    vi.mocked(client.getDepth).mockResolvedValue({
      symbol: 'BTCUSDT',
      snapshots: [{ ts_ms: 1000, source: 'binance', bids: [], asks: [], imbalance: 0 }],
    });
    const { result } = renderHook(() => useDepthStream('BTCUSDT'));
    await flush();

    expect(result.current.snapshots.map((s) => s.ts_ms)).toEqual([1000]);
    expect(FakeEventSource.instances).toHaveLength(1);

    act(() => {
      FakeEventSource.instances[0].depth({
        symbol: 'BTCUSDT',
        ts_ms: 2000,
        source: 'coinbase',
        bids: [{ price: 1, size: 2 }],
        asks: [{ price: 3, size: 4 }],
        imbalance: 0.5,
      });
    });
    expect(result.current.snapshots.map((s) => s.ts_ms)).toEqual([1000, 2000]);
  });

  it('reconnects with backoff after the stream fails', async () => {
    renderHook(() => useDepthStream('BTCUSDT'));
    await flush();
    expect(FakeEventSource.instances).toHaveLength(1);

    act(() => FakeEventSource.instances[0].fail());
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });

    expect(FakeEventSource.instances).toHaveLength(2);
  });

  it('does nothing without a symbol', async () => {
    renderHook(() => useDepthStream(''));
    await flush();
    expect(FakeEventSource.instances).toHaveLength(0);
    expect(client.getDepth).not.toHaveBeenCalled();
  });
});
