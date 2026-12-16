import { render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import JournalInsightsPanel, { busiestBucket } from './JournalInsightsPanel';
import type { JournalInsights } from '../types';

const { getJournalInsights } = vi.hoisted(() => ({
  getJournalInsights: vi.fn(),
}));

vi.mock('../api/client', () => ({ client: { getJournalInsights } }));

function insights(overrides: Partial<JournalInsights> = {}): JournalInsights {
  return {
    total: 5,
    tagged: 3,
    untagged: 2,
    tags: [
      { key: 'setup', count: 2 },
      { key: 'mistake', count: 1 },
    ],
    symbols: [
      { key: 'BTCUSDT', count: 3 },
      { key: 'ETHUSDT', count: 2 },
    ],
    hours: Array.from({ length: 24 }, (_, hour) => (hour === 9 ? 3 : hour === 14 ? 2 : 0)),
    weekdays: [1, 2, 1, 0, 1, 0, 0],
    avg_note_length: 18.4,
    shortest_note_length: 5,
    longest_note_length: 40,
    first_anchor_ms: 1_700_000_000_000,
    last_anchor_ms: 1_700_100_000_000,
    ...overrides,
  };
}

beforeEach(() => {
  getJournalInsights.mockReset().mockResolvedValue(insights());
});

describe('JournalInsightsPanel', () => {
  it('reads the caller journal and summarizes it', async () => {
    render(<JournalInsightsPanel />);

    await screen.findByText(/Journal Insights/);
    expect(getJournalInsights).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId('journal-totals')).toHaveTextContent(
      '5 notes · 3 tagged · 2 untagged',
    );
    expect(screen.getByText(/avg 18\.4 characters/)).toBeInTheDocument();
  });

  it('ranks tags and symbols', async () => {
    render(<JournalInsightsPanel />);

    await screen.findByText(/Journal Insights/);
    expect(screen.getByTestId('journal-tags')).toHaveTextContent(/setup\s*2/);
    expect(screen.getByTestId('journal-tags')).toHaveTextContent(/mistake\s*1/);
    expect(screen.getByTestId('journal-symbols')).toHaveTextContent(/BTCUSDT\s*3/);
  });

  it('names the busiest UTC hour', async () => {
    render(<JournalInsightsPanel />);

    expect(await screen.findByText(/Busiest hour 09:00 UTC · 3 notes/)).toBeInTheDocument();
  });

  it('says so when the journal is empty', async () => {
    getJournalInsights.mockResolvedValue(
      insights({ total: 0, tagged: 0, untagged: 0, tags: [], symbols: [], first_anchor_ms: null, last_anchor_ms: null }),
    );
    render(<JournalInsightsPanel />);

    expect(await screen.findByText(/No notes yet/)).toBeInTheDocument();
  });

  it('surfaces a failed read', async () => {
    getJournalInsights.mockRejectedValue(new Error('command-service unavailable'));
    render(<JournalInsightsPanel />);

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'command-service unavailable',
    );
  });

  it('re-reads when told the notes changed', async () => {
    const { rerender } = render(<JournalInsightsPanel version={0} />);
    await waitFor(() => expect(getJournalInsights).toHaveBeenCalledTimes(1));

    rerender(<JournalInsightsPanel version={1} />);

    await waitFor(() => expect(getJournalInsights).toHaveBeenCalledTimes(2));
  });
});

describe('journal helpers', () => {
  it('picks the busiest bucket and breaks ties by index', () => {
    const hours = Array.from({ length: 24 }, () => 0);
    hours[10] = 2;
    hours[20] = 2;

    expect(busiestBucket(hours)).toEqual({ index: 10, count: 2 });
    expect(busiestBucket(Array.from({ length: 24 }, () => 0))).toEqual({
      index: 0,
      count: 0,
    });
  });
});
