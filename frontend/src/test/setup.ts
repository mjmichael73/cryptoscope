import '@testing-library/jest-dom/vitest';
import { cleanup } from '@testing-library/react';
import { afterEach } from 'vitest';

afterEach(() => cleanup());

// Recharts' ResponsiveContainer observes its box; jsdom has no ResizeObserver
// and reports a 0x0 rect, so the stub also reports a usable size on observe.
if (!('ResizeObserver' in globalThis)) {
  class ResizeObserverMock {
    private readonly callback: ResizeObserverCallback;

    constructor(callback: ResizeObserverCallback) {
      this.callback = callback;
    }

    observe(target: Element) {
      const entry = {
        target,
        contentRect: {
          width: 800,
          height: 400,
          top: 0,
          left: 0,
          bottom: 400,
          right: 800,
          x: 0,
          y: 0,
        },
      } as unknown as ResizeObserverEntry;
      this.callback([entry], this as unknown as ResizeObserver);
    }

    unobserve() {}

    disconnect() {}
  }
  globalThis.ResizeObserver = ResizeObserverMock as unknown as typeof ResizeObserver;
}
