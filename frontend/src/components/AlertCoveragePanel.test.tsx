import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import AlertCoveragePanel from './AlertCoveragePanel';

const { getAlertCoverage } = vi.hoisted(() => ({ getAlertCoverage: vi.fn() }));
vi.mock('../api/client', () => ({ client: { getAlertCoverage } }));

describe('AlertCoveragePanel', () => {
  beforeEach(() => { getAlertCoverage.mockReset(); });

  it('marks covered and uncovered symbols', async () => {
    getAlertCoverage.mockResolvedValue({
      now_ms: 1_700_000_000_000,
      rows: [
        {
          symbol: 'BTCUSDT', active_rules: 2, snoozed_rules: 0, paused_rules: 1,
          total_rules: 3, covered: true, last_trigger_ms: 1_699_000_000_000,
          next_snooze_ms: null,
        },
        {
          symbol: 'SOLUSDT', active_rules: 0, snoozed_rules: 1, paused_rules: 0,
          total_rules: 1, covered: false, last_trigger_ms: null,
          next_snooze_ms: 1_700_060_000_000,
        },
      ],
    });
    render(<AlertCoveragePanel symbols={['BTCUSDT', 'SOLUSDT']} />);
    expect(await screen.findByText('Covered')).toBeInTheDocument();
    expect(getAlertCoverage).toHaveBeenCalledWith(['BTCUSDT', 'SOLUSDT']);
    expect(screen.getByText('Uncovered')).toBeInTheDocument();
  });

  it('shows errors without hiding the rest of the page', async () => {
    getAlertCoverage.mockRejectedValue(new Error('coverage down'));
    render(<AlertCoveragePanel symbols={['BTCUSDT']} />);
    expect(await screen.findByRole('alert')).toHaveTextContent('coverage down');
  });

  it('skips fetching when no symbols are present', () => {
    render(<AlertCoveragePanel symbols={[]} />);
    expect(getAlertCoverage).not.toHaveBeenCalled();
  });
});
