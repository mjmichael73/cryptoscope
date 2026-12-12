import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import IndicatorChart from './IndicatorChart';

describe('IndicatorChart', () => {
  it('shows the empty state without series', () => {
    render(<IndicatorChart series={[]} />);

    expect(screen.getByText('No indicator data')).toBeInTheDocument();
  });

  it('merges series that start at different offsets', () => {
    const { container } = render(
      <IndicatorChart
        height={220}
        series={[
          {
            key: 'rsi',
            label: 'RSI',
            color: '#fff',
            points: [
              { time_ms: 2_000, value: 60 },
              { time_ms: 3_000, value: 55 },
            ],
          },
          {
            key: 'macd',
            label: 'MACD',
            color: '#0f0',
            points: [{ time_ms: 3_000, value: 1.5 }],
          },
        ]}
      />,
    );

    expect(container.querySelector('svg')).not.toBeNull();
    expect(container.querySelectorAll('.recharts-line').length).toBe(2);
  });
});
