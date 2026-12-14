import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import CandleChart from './CandleChart';
import type { Candle } from '../types';

const candles: Candle[] = [
  { open_time_ms: 1_700_000_000_000, open: 100, high: 110, low: 90, close: 105, volume: 10 },
  { open_time_ms: 1_700_000_060_000, open: 105, high: 115, low: 95, close: 100, volume: 8 },
];

describe('CandleChart', () => {
  it('shows the empty state without candles', () => {
    render(<CandleChart candles={[]} />);

    expect(screen.getByText('No candle data')).toBeInTheDocument();
  });

  it('renders a chart for candles', () => {
    const { container, rerender } = render(<CandleChart candles={candles} />);

    expect(container.querySelector('svg')).not.toBeNull();
    expect(container.querySelector('.recharts-line')).not.toBeNull();

    rerender(<CandleChart candles={[...candles, { ...candles[1], open_time_ms: 1_700_000_120_000 }]} />);
    expect(container.querySelector('svg')).not.toBeNull();
  });

  it('accepts markers, overlays, and prints', () => {
    const { container } = render(
      <CandleChart
        candles={candles}
        markers={[{ open_time_ms: candles[0].open_time_ms, close: 105, value: 1 }]}
        overlays={[
          {
            key: 'sma',
            label: 'SMA',
            color: '#fff',
            points: [{ time_ms: candles[1].open_time_ms, value: 102 }],
          },
        ]}
        prints={[
          { ts_ms: candles[0].open_time_ms + 1, price: 104, size: 2, buy: true, notional: 208 },
          { ts_ms: candles[0].open_time_ms + 2, price: 101, size: 3, buy: false, notional: 303 },
        ]}
      />,
    );

    expect(container.querySelector('svg')).not.toBeNull();
    expect(container.querySelectorAll('.recharts-scatter').length).toBe(3);
  });

  it('draws support and resistance levels as reference lines', () => {
    const { container } = render(
      <CandleChart
        candles={candles}
        levels={[
          { price: 95, kind: 'support', touches: 3, last_touch_ms: 1 },
          { price: 112, kind: 'resistance', touches: 2, last_touch_ms: 2 },
        ]}
      />,
    );

    expect(container.querySelectorAll('.recharts-reference-line').length).toBe(2);
  });
});
