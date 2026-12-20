import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { AlertRule, OptimizationRun } from '../types';
import OptimizationPanel, { POLL_MS } from './OptimizationPanel';

const { createOptimizationRun, getOptimizationRun } = vi.hoisted(() => ({
  createOptimizationRun: vi.fn(),
  getOptimizationRun: vi.fn(),
}));
vi.mock('../api/client', () => ({
  client: { createOptimizationRun, getOptimizationRun },
}));

const rule: AlertRule = {
  id: 'rule-1',
  tenant_id: 'tenant-1',
  symbol: 'BTCUSDT',
  symbol_b: null,
  comparator: 'above',
  threshold: 100,
  status: 'active',
  created_at: '2026-12-01T00:00:00Z',
  updated_at: '2026-12-01T00:00:00Z',
  interval: '1m',
  window_seconds: null,
  cooldown_seconds: 300,
  expression: null,
  schema_version: 1,
};

const best = {
  threshold: 110,
  window_seconds: null,
  in_sample_triggers: 6,
  out_sample_triggers: 3,
  in_sample_score: 2.4,
  out_sample_score: 1.8,
  overfit_delta: 0.6,
};

const run = (overrides: Partial<OptimizationRun> = {}): OptimizationRun => ({
  id: 'run-1',
  tenant_id: 'tenant-1',
  rule_id: 'rule-1',
  symbol: 'BTCUSDT',
  symbol_b: null,
  interval: '1m',
  comparator: 'above',
  threshold: 100,
  window_seconds: null,
  cooldown_seconds: 300,
  from_ms: 0,
  to_ms: 1000,
  status: 'succeeded',
  combinations: 2,
  completed: 2,
  best,
  result: {
    train_fraction: 0.7,
    split_ms: 700,
    combinations: 2,
    completed: 2,
    best,
    rows: [
      best,
      {
        threshold: 100,
        window_seconds: null,
        in_sample_triggers: 8,
        out_sample_triggers: 1,
        in_sample_score: 3.2,
        out_sample_score: -0.4,
        overfit_delta: 3.6,
      },
    ],
  },
  error: null,
  created_at: '2026-12-01T00:00:00Z',
  started_at: '2026-12-01T00:00:01Z',
  finished_at: '2026-12-01T00:00:02Z',
  ...overrides,
});

beforeEach(() => {
  createOptimizationRun.mockReset().mockResolvedValue(run());
  getOptimizationRun.mockReset().mockResolvedValue(run());
});

describe('OptimizationPanel', () => {
  it('seeds the sweep from the rule and queues the parsed grid', async () => {
    const user = userEvent.setup();
    render(<OptimizationPanel rule={rule} onApply={vi.fn()} onClose={vi.fn()} />);

    const thresholds = screen.getByLabelText('Threshold sweep');
    await user.clear(thresholds);
    await user.type(thresholds, '100, 110, 120');
    await user.click(screen.getByRole('button', { name: 'Run optimization' }));

    expect(createOptimizationRun).toHaveBeenCalledWith('rule-1', {
      days: 7,
      train_fraction: 0.7,
      grid: { thresholds: [100, 110, 120], windows: [] },
    });
  });

  it('renders both splits and applies a ranked row', async () => {
    const user = userEvent.setup();
    const onApply = vi.fn();
    render(<OptimizationPanel rule={rule} onApply={onApply} onClose={vi.fn()} />);

    await user.click(screen.getByRole('button', { name: 'Run optimization' }));
    const table = await screen.findByRole('table', { name: 'Optimization ranking' });
    expect(table).toBeInTheDocument();
    expect(screen.getByText('0.60')).toBeInTheDocument();
    expect(screen.getByText('3.60')).toBeInTheDocument();

    await user.click(screen.getAllByRole('button', { name: /Apply threshold/ })[0]);
    expect(onApply).toHaveBeenCalledWith(110, null);
  });

  it('keeps polling a queued run until it finishes', async () => {
    vi.useFakeTimers();
    try {
      createOptimizationRun.mockResolvedValue(run({ status: 'pending', result: null, best: null }));
      getOptimizationRun.mockResolvedValue(run());
      render(<OptimizationPanel rule={rule} onApply={vi.fn()} onClose={vi.fn()} />);

      await act(async () => {
        screen.getByRole('button', { name: 'Run optimization' }).click();
      });
      expect(getOptimizationRun).not.toHaveBeenCalled();
      await act(async () => {
        await vi.advanceTimersByTimeAsync(POLL_MS);
      });
      expect(getOptimizationRun).toHaveBeenCalledWith('run-1');
    } finally {
      vi.useRealTimers();
    }
  });

  it('reports a failed run and shows its error', async () => {
    const user = userEvent.setup();
    createOptimizationRun.mockResolvedValue(
      run({ status: 'failed', result: null, best: null, error: 'query-service unavailable' }),
    );
    render(<OptimizationPanel rule={rule} onApply={vi.fn()} onClose={vi.fn()} />);

    await user.click(screen.getByRole('button', { name: 'Run optimization' }));

    expect(await screen.findByText('query-service unavailable')).toBeInTheDocument();
  });

  it('reports a queueing failure without losing the form', async () => {
    const user = userEvent.setup();
    createOptimizationRun.mockRejectedValue(new Error('grid too large'));
    render(<OptimizationPanel rule={rule} onApply={vi.fn()} onClose={vi.fn()} />);

    await user.click(screen.getByRole('button', { name: 'Run optimization' }));

    expect(await screen.findByText('grid too large')).toBeInTheDocument();
    expect(screen.getByLabelText('Threshold sweep')).toBeInTheDocument();
  });
});
