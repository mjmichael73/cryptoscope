import { render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import DataQualityPanel, { coverageTone, statusTone } from './DataQualityPanel';
import type { DataQualityReport, DataQualityRow } from '../types';

const { getDataQuality } = vi.hoisted(() => ({ getDataQuality: vi.fn() }));

vi.mock('../api/client', () => ({ client: { getDataQuality } }));

function row(overrides: Partial<DataQualityRow> = {}): DataQualityRow {
  return {
    symbol: 'BTCUSDT',
    bars: 10,
    expected_bars: 13,
    missing_bars: 3,
    gap_count: 1,
    max_gap_ms: 240_000,
    duplicates: 0,
    off_grid: 0,
    zero_volume: 0,
    coverage_pct: 76.92,
    stale: false,
    stale_after_ms: 120_000,
    status: 'degraded',
    ...overrides,
  };
}

function report(overrides: Partial<DataQualityReport> = {}): DataQualityReport {
  return {
    interval: '1m',
    from_ms: 0,
    to_ms: 0,
    step_ms: 60_000,
    symbols: 2,
    healthy: 1,
    degraded: 1,
    stale: 0,
    empty: 0,
    total_bars: 15,
    total_missing: 3,
    rows: [row(), row({ symbol: 'ETHUSDT', missing_bars: 0, gap_count: 0, coverage_pct: 100, status: 'ok' })],
    worst: [row()],
    ...overrides,
  };
}

beforeEach(() => {
  getDataQuality.mockReset().mockResolvedValue(report());
});

describe('DataQualityPanel', () => {
  it('reads the audit for the interval and summarizes it', async () => {
    render(<DataQualityPanel interval="1m" />);

    await screen.findByText(/Data Quality \(1m\)/);
    expect(getDataQuality).toHaveBeenCalledWith('1m');
    expect(screen.getByTestId('quality-summary')).toHaveTextContent(
      '1 ok · 1 degraded · 0 stale · 0 empty',
    );
    expect(screen.getByText(/3 missing bars across 15 stored/)).toBeInTheDocument();
  });

  it('lists each symbol with its coverage and gaps', async () => {
    render(<DataQualityPanel interval="1m" />);

    await screen.findByText(/Data Quality/);
    const rows = screen.getAllByTestId('quality-row');
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent('BTCUSDT');
    expect(rows[0]).toHaveTextContent('76.9%');
    expect(rows[0]).toHaveTextContent('1 gap');
    expect(rows[1]).toHaveTextContent('100.0%');
  });

  it('shows off-grid timestamps instead of hiding them', async () => {
    getDataQuality.mockResolvedValue(
      report({ rows: [row({ off_grid: 2, status: 'degraded' })] }),
    );
    render(<DataQualityPanel interval="1m" />);

    const [row_] = await screen.findAllByTestId('quality-row');
    expect(row_).toHaveTextContent('2');
    expect(row_).toHaveTextContent('degraded');
  });

  it('marks a stale series in the table', async () => {
    getDataQuality.mockResolvedValue(
      report({
        rows: [row({ stale: true, status: 'stale' })],
        worst: [row({ stale: true, status: 'stale' })],
      }),
    );
    render(<DataQualityPanel interval="1m" />);

    const [row_] = await screen.findAllByTestId('quality-row');
    expect(row_).toHaveTextContent('stale');
  });

  it('says so when nothing is tracked', async () => {
    getDataQuality.mockResolvedValue(
      report({ symbols: 0, healthy: 0, degraded: 0, rows: [], worst: [], total_bars: 0, total_missing: 0 }),
    );
    render(<DataQualityPanel interval="1m" />);

    expect(await screen.findByText(/No tracked symbols/)).toBeInTheDocument();
  });

  it('surfaces a failed read', async () => {
    getDataQuality.mockRejectedValue(new Error('query-service unavailable'));
    render(<DataQualityPanel interval="1m" />);

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'query-service unavailable',
    );
  });

  it('re-reads when the interval changes', async () => {
    const { rerender } = render(<DataQualityPanel interval="1m" />);
    await waitFor(() => expect(getDataQuality).toHaveBeenCalledTimes(1));

    rerender(<DataQualityPanel interval="1h" />);

    await waitFor(() => expect(getDataQuality).toHaveBeenCalledWith('1h'));
  });
});

describe('data-quality helpers', () => {
  it('tones coverage by how much is missing', () => {
    expect(coverageTone(100)).toContain('green');
    expect(coverageTone(90)).toContain('amber');
    expect(coverageTone(60)).toContain('red');
  });

  it('tones each status', () => {
    expect(statusTone('ok')).toContain('green');
    expect(statusTone('degraded')).toContain('amber');
    expect(statusTone('stale')).toContain('red');
    expect(statusTone('empty')).toContain('gray');
  });
});
