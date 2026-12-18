import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import CandleChart from './CandleChart';
import type {
  Candle,
  PaChartPattern,
  PaStructureEvent,
  PaSwing,
  PaTrendline,
} from '../types';

const candles: Candle[] = [
  { open_time_ms: 1_700_000_000_000, open: 100, high: 110, low: 90, close: 105, volume: 10 },
  { open_time_ms: 1_700_000_060_000, open: 105, high: 115, low: 95, close: 100, volume: 8 },
];

const paSwings: PaSwing[] = [
  {
    kind: 'high',
    price: 110,
    open_time_ms: candles[0].open_time_ms,
    confirmed_at_ms: candles[0].open_time_ms,
    label: 'HH',
  },
  {
    kind: 'low',
    price: 95,
    open_time_ms: candles[1].open_time_ms,
    confirmed_at_ms: candles[1].open_time_ms,
    label: 'HL',
  },
];

const paEvent: PaStructureEvent = {
  kind: 'bos',
  direction: 'bullish',
  level: 105,
  swing_time_ms: candles[0].open_time_ms,
  open_time_ms: candles[1].open_time_ms,
  close: 106,
  confluence: [],
};

const paTrendline: PaTrendline = {
  kind: 'support',
  slope_per_bar: 1,
  start_ms: candles[0].open_time_ms,
  end_ms: candles[1].open_time_ms,
  points: [
    { open_time_ms: candles[0].open_time_ms, price: 92 },
    { open_time_ms: candles[1].open_time_ms, price: 97 },
  ],
  touches: 2,
  broken: false,
  broken_at_ms: null,
  channel_offset: 10,
  channel_points: [
    { open_time_ms: candles[0].open_time_ms, price: 102 },
    { open_time_ms: candles[1].open_time_ms, price: 107 },
  ],
};

const paPattern: PaChartPattern = {
  name: 'double_top',
  family: 'reversal',
  direction: 'bearish',
  status: 'forming',
  points: [
    { open_time_ms: candles[0].open_time_ms, price: 110 },
    { open_time_ms: candles[1].open_time_ms, price: 95 },
  ],
  trigger: 95,
  invalidation: 110,
  target: 80,
  breakout_ms: null,
  touches: 2,
  confluence: [],
};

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

  it('renders swing labels and structure-break lines', () => {
    const { container } = render(
      <CandleChart candles={candles} paSwings={paSwings} paEvents={[paEvent]} />,
    );

    expect(screen.getByText('HH')).toBeInTheDocument();
    expect(screen.getByText('HL')).toBeInTheDocument();
    // The close line plus one event segment.
    expect(container.querySelectorAll('.recharts-line').length).toBe(2);
  });

  it('draws trendline, channel, and pattern segments as their own lines', () => {
    const { container } = render(
      <CandleChart
        candles={candles}
        paTrendlines={[paTrendline]}
        paPatterns={[paPattern]}
      />,
    );

    // The close line, trendline, channel, and one pattern segment.
    expect(container.querySelectorAll('.recharts-line').length).toBe(4);
  });
});
