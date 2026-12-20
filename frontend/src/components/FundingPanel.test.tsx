import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import FundingPanel, { gaugeWidth } from './FundingPanel';

const { listDerivatives } = vi.hoisted(() => ({ listDerivatives: vi.fn() }));
vi.mock('../api/client', () => ({ client: { listDerivatives } }));

const sample = (overrides: Partial<Record<string, unknown>> = {}) => ({
  symbol: 'BTCUSDT',
  ts_ms: 1_700_000_000_000,
  funding_rate: 0.0001,
  annualized_funding_pct: 10.95,
  mark_price: 42_000,
  open_interest: 12_345,
  long_short_ratio: 1.75,
  source: 'binance',
  ...overrides,
});

beforeEach(() => {
  listDerivatives.mockReset().mockResolvedValue([sample()]);
});

describe('FundingPanel', () => {
  it('renders the latest funding, gauge, and derivatives context', async () => {
    render(<FundingPanel symbol="BTCUSDT" />);

    expect(await screen.findByText(/10\.95%/)).toBeInTheDocument();
    const gauge = screen.getByRole('meter', { name: 'Funding gauge' });
    expect(gauge).toHaveAttribute('aria-valuenow', '10.95');
    expect(screen.getByText(/12,345/)).toBeInTheDocument();
    expect(screen.getByText(/1\.75/)).toBeInTheDocument();
    expect(listDerivatives).toHaveBeenCalledWith('BTCUSDT', 96);
  });

  it('renders the newest sample when history is present', async () => {
    listDerivatives.mockResolvedValue([
      sample({ ts_ms: 1, annualized_funding_pct: -4.5, funding_rate: -0.0000411 }),
      sample({ ts_ms: 2, annualized_funding_pct: 21.9, funding_rate: 0.0002 }),
    ]);

    render(<FundingPanel symbol="BTCUSDT" />);

    expect(await screen.findByText(/21\.90%/)).toBeInTheDocument();
    expect(screen.getByRole('img', { name: 'Funding history' })).toBeInTheDocument();
  });

  it('charts open interest and long/short history too', async () => {
    listDerivatives.mockResolvedValue([
      sample({ ts_ms: 1, open_interest: 100, long_short_ratio: 1.1 }),
      sample({ ts_ms: 2, open_interest: 120, long_short_ratio: 1.3 }),
    ]);

    render(<FundingPanel symbol="BTCUSDT" />);

    expect(
      await screen.findByRole('img', { name: 'Open interest history' }),
    ).toBeInTheDocument();
    expect(screen.getByRole('img', { name: 'Long/short history' })).toBeInTheDocument();
  });

  it('skips a series whose samples are all null', async () => {
    listDerivatives.mockResolvedValue([
      sample({ ts_ms: 1, open_interest: null }),
      sample({ ts_ms: 2, open_interest: null }),
    ]);

    render(<FundingPanel symbol="BTCUSDT" />);

    expect(await screen.findByRole('img', { name: 'Funding history' })).toBeInTheDocument();
    expect(
      screen.queryByRole('img', { name: 'Open interest history' }),
    ).not.toBeInTheDocument();
  });

  it('says when there are no samples yet', async () => {
    listDerivatives.mockResolvedValue([]);
    render(<FundingPanel symbol="BTCUSDT" />);

    expect(await screen.findByText('No derivatives samples yet.')).toBeInTheDocument();
  });

  it('shows API errors', async () => {
    listDerivatives.mockRejectedValue(new Error('derivatives unavailable'));
    render(<FundingPanel symbol="BTCUSDT" />);

    expect(await screen.findByRole('alert')).toHaveTextContent('derivatives unavailable');
  });
});

describe('gaugeWidth', () => {
  it('clamps the annualized percentage to the gauge span', () => {
    expect(gaugeWidth(10.95)).toBeCloseTo(10.95);
    expect(gaugeWidth(-25)).toBe(25);
    expect(gaugeWidth(500)).toBe(100);
  });
});
