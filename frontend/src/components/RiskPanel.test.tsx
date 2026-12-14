import { render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import RiskPanel from './RiskPanel';

const { getRisk } = vi.hoisted(() => ({ getRisk: vi.fn() }));

vi.mock('../api/client', () => ({ client: { getRisk } }));

const REPORT = {
  symbol: 'BTCUSDT',
  interval: '1h',
  from_ms: 0,
  to_ms: 180_000,
  bars: 3,
  first_close: 100,
  last_close: 120,
  total_return_pct: 20,
  annualized_volatility_pct: 55.5,
  sharpe: 1.25,
  sortino: 1.75,
  max_drawdown_pct: 20,
  current_drawdown_pct: 0,
  var_95_pct: 9,
  expected_shortfall_95_pct: 10,
  win_rate_pct: 50,
  best_bar_pct: 50,
  worst_bar_pct: -20,
  drawdowns: [
    { peak_ms: 0, trough_ms: 60_000, drawdown_pct: 20, recovery_ms: 120_000 },
  ],
};

beforeEach(() => {
  getRisk.mockReset().mockResolvedValue(REPORT);
});

describe('RiskPanel', () => {
  it('reads the series and renders its metrics and drawdowns', async () => {
    render(<RiskPanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByText('Sharpe')).toBeInTheDocument();
    expect(getRisk).toHaveBeenCalledWith('BTCUSDT', '1h');
    expect(screen.getByText('1.25')).toBeInTheDocument();
    // Total return, max drawdown, and the episode depth all read 20.00%.
    expect(screen.getAllByText('20.00%')).toHaveLength(3);
    expect(screen.getByText('9.00%')).toBeInTheDocument();
    expect(screen.getByText('3 bars · annualized by the interval')).toBeInTheDocument();
    expect(screen.getAllByRole('row')).toHaveLength(2);
  });

  it('reports a null metric as a dash', async () => {
    getRisk.mockResolvedValue({ ...REPORT, sharpe: null, sortino: null });
    render(<RiskPanel symbol="BTCUSDT" interval="1h" />);

    await screen.findByText('Sharpe');
    expect(screen.getAllByText('—')).toHaveLength(2);
  });

  it('marks an unrecovered drawdown as open', async () => {
    getRisk.mockResolvedValue({
      ...REPORT,
      drawdowns: [{ peak_ms: 0, trough_ms: 60_000, drawdown_pct: 20, recovery_ms: null }],
    });
    render(<RiskPanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByText('Open')).toBeInTheDocument();
  });

  it('shows an empty state without drawdowns', async () => {
    getRisk.mockResolvedValue({ ...REPORT, drawdowns: [] });
    render(<RiskPanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByText('No drawdowns in this window.')).toBeInTheDocument();
  });

  it('surfaces a failed read', async () => {
    getRisk.mockRejectedValue(new Error('query-service unavailable'));
    render(<RiskPanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByRole('alert')).toHaveTextContent('query-service unavailable');
  });

  it('re-reads when the series changes', async () => {
    const { rerender } = render(<RiskPanel symbol="BTCUSDT" interval="1h" />);
    await waitFor(() => expect(getRisk).toHaveBeenCalledTimes(1));

    rerender(<RiskPanel symbol="ETHUSDT" interval="5m" />);

    await waitFor(() => expect(getRisk).toHaveBeenCalledWith('ETHUSDT', '5m'));
  });
});
