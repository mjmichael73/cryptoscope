import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import PriceActionPanel, { type PriceActionOverlays } from './PriceActionPanel';
import type { PriceActionReport } from '../types';

function report(overrides: Partial<PriceActionReport> = {}): PriceActionReport {
  return {
    symbol: 'BTCUSDT',
    interval: '1m',
    from_ms: 0,
    to_ms: 600_000,
    bars: 10,
    close: 100,
    structure: {
      trend: 'up',
      bias: 'bullish',
      swings: [
        {
          kind: 'low',
          price: 95,
          open_time_ms: 60_000,
          confirmed_at_ms: 120_000,
          label: 'HL',
        },
      ],
      events: [
        {
          kind: 'bos',
          direction: 'bullish',
          level: 102,
          swing_time_ms: 60_000,
          open_time_ms: 180_000,
          close: 103,
          confluence: [
            {
              source: 'levels',
              detail: 'Resistance 102.00',
              distance_pct: 0.1,
              direction: 'bearish',
            },
          ],
        },
      ],
    },
    patterns: [
      {
        name: 'double_top',
        family: 'reversal',
        direction: 'bearish',
        status: 'confirmed',
        points: [{ open_time_ms: 0, price: 100 }],
        trigger: 95,
        invalidation: 100,
        target: 90,
        breakout_ms: 240_000,
        touches: 2,
        confluence: [
          {
            source: 'smc',
            detail: 'Bearish FVG 94.00-96.00',
            distance_pct: 0.2,
            direction: 'bearish',
          },
        ],
      },
    ],
    trendlines: [
      {
        kind: 'support',
        slope_per_bar: 0.5,
        start_ms: 0,
        end_ms: 300_000,
        points: [
          { open_time_ms: 0, price: 90 },
          { open_time_ms: 300_000, price: 95 },
        ],
        touches: 3,
        broken: false,
        broken_at_ms: null,
        channel_offset: 10,
        channel_points: [],
      },
    ],
    mtf: {
      intervals: [
        {
          interval: '1h',
          bars: 200,
          trend: 'down',
          last_event: 'choch',
          bias: 'bearish',
          score: -1,
        },
      ],
      consensus: { score: -0.6, label: 'bearish', aligned: 2, total: 3 },
      conflicts: ['1h down while 5m up'],
    },
    ...overrides,
  };
}

const allOn: PriceActionOverlays = {
  swings: true,
  breaks: true,
  trendlines: true,
  patterns: true,
};

function renderPanel(overrides: Partial<Parameters<typeof PriceActionPanel>[0]> = {}) {
  return render(
    <PriceActionPanel
      report={report()}
      error={null}
      overlays={allOn}
      onOverlaysChange={() => {}}
      {...overrides}
    />,
  );
}

describe('PriceActionPanel', () => {
  it('shows the structure trend and MTF consensus', () => {
    renderPanel();

    expect(screen.getByTestId('pa-trend')).toHaveTextContent('Up');
    expect(screen.getByTestId('pa-mtf-consensus')).toHaveTextContent('Bearish');
  });

  it('lists structure events with their confluence', () => {
    renderPanel();

    const row = screen.getByTestId('pa-event-row');
    expect(row).toHaveTextContent('BOS');
    expect(row).toHaveTextContent('Resistance 102.00');
  });

  it('lists patterns with status and levels', () => {
    renderPanel();

    const row = screen.getByTestId('pa-pattern-row');
    expect(row).toHaveTextContent('double top');
    expect(row).toHaveTextContent('Confirmed');
    expect(row).toHaveTextContent('Trigger 95');
    expect(row).toHaveTextContent('Target 90');
    expect(row).toHaveTextContent('Bearish FVG 94.00-96.00');
  });

  it('lists trendlines with their touches', () => {
    renderPanel();

    const row = screen.getByTestId('pa-trendline-row');
    expect(row).toHaveTextContent('support');
    expect(row).toHaveTextContent('3 touches');
  });

  it('shows MTF rows and conflicts', () => {
    renderPanel();

    expect(screen.getByTestId('pa-mtf-row')).toHaveTextContent('1h');
    expect(screen.getByTestId('pa-mtf-conflict')).toHaveTextContent(
      '1h down while 5m up',
    );
  });

  it('toggles one overlay without touching the others', async () => {
    const onChange = vi.fn();
    const user = userEvent.setup();
    renderPanel({ onOverlaysChange: onChange });

    await user.click(screen.getByLabelText('Pattern outlines'));

    expect(onChange).toHaveBeenCalledWith({ ...allOn, patterns: false });
  });

  it('renders an error', () => {
    renderPanel({ report: null, error: 'failed to load price action' });

    expect(screen.getByRole('alert')).toHaveTextContent(
      'failed to load price action',
    );
  });
});
