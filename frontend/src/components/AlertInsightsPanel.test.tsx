import { render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { client } from '../api/client';
import type { AlertInsights } from '../types';
import AlertInsightsPanel from './AlertInsightsPanel';

vi.mock('../api/client', () => ({
  client: { getAlertInsights: vi.fn() },
}));

const report = (overrides: Partial<AlertInsights> = {}): AlertInsights => ({
  days: 30,
  from_ms: 0,
  to_ms: 1000,
  total: 10,
  busiest_rule_id: 'rule-1',
  rules: [
    { rule_id: 'rule-1', symbol: 'BTCUSDT', triggers: 5, share_pct: 50, last_trigger_ms: 900, median_gap_seconds: 7200 },
    { rule_id: 'rule-2', symbol: 'ETHUSDT', triggers: 2, share_pct: 20, last_trigger_ms: 800, median_gap_seconds: null },
  ],
  symbols: [
    { symbol: 'BTCUSDT', triggers: 7 },
    { symbol: 'ETHUSDT', triggers: 3 },
  ],
  hours: Array.from({ length: 24 }, (_, hour) => (hour === 5 ? 3 : hour === 12 ? 2 : 0)),
  ...overrides,
});

beforeEach(() => {
  vi.mocked(client.getAlertInsights).mockReset().mockResolvedValue(report());
});
afterEach(() => {
  vi.restoreAllMocks();
});

describe('AlertInsightsPanel', () => {
  it('requests the window and summarizes the history', async () => {
    render(<AlertInsightsPanel days={30} />);

    expect(await screen.findByText('10 triggers')).toBeInTheDocument();
    expect(client.getAlertInsights).toHaveBeenCalledWith(30);
    expect(screen.getByText('BTCUSDT · 5')).toBeInTheDocument();
    expect(screen.getByText('BTCUSDT · 7')).toBeInTheDocument();
    // The busiest rule's gap appears in its summary card and its ranking row.
    expect(screen.getAllByText('2.0h')).toHaveLength(2);
    expect(screen.getByText('5 · 50%')).toBeInTheDocument();
  });

  it('draws one histogram bar per UTC hour', async () => {
    render(<AlertInsightsPanel />);

    const histogram = await screen.findByRole('img', {
      name: 'Trigger count by UTC hour',
    });
    expect(histogram.children).toHaveLength(24);
  });

  it('shows an empty state without triggers', async () => {
    vi.mocked(client.getAlertInsights).mockResolvedValue(
      report({ total: 0, rules: [], symbols: [], busiest_rule_id: null }),
    );
    render(<AlertInsightsPanel />);

    expect(await screen.findByText('No triggers in this window.')).toBeInTheDocument();
  });

  it('reports a fetch failure', async () => {
    vi.mocked(client.getAlertInsights).mockRejectedValue(new Error('gateway down'));
    render(<AlertInsightsPanel />);

    expect(await screen.findByText('gateway down')).toBeInTheDocument();
  });
});
