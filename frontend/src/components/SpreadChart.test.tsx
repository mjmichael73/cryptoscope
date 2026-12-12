import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import SpreadChart from './SpreadChart';

describe('SpreadChart', () => {
  it('shows the empty state without points', () => {
    render(<SpreadChart points={[]} band={null} />);

    expect(screen.getByText('No aligned candles for this pair')).toBeInTheDocument();
  });

  it('draws the percentile band when one is loaded', () => {
    const { container } = render(
      <SpreadChart
        points={[
          { time_ms: 1_000, bps: -4 },
          { time_ms: 2_000, bps: 6 },
        ]}
        band={{ lower: -5, upper: 5 }}
      />,
    );

    expect(container.querySelector('svg')).not.toBeNull();
    expect(container.querySelector('.recharts-reference-area')).not.toBeNull();
  });

  it('draws without a band when there is too little data', () => {
    const { container } = render(
      <SpreadChart points={[{ time_ms: 1_000, bps: 2 }]} band={null} />,
    );

    expect(container.querySelector('svg')).not.toBeNull();
    expect(container.querySelector('.recharts-reference-area')).toBeNull();
  });
});
