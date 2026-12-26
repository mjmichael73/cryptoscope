import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import PortfolioPage from './Portfolio';

const {
  listPortfolios,
  createPortfolio,
  getPortfolio,
  valuePortfolio,
  valuePortfolioRisk,
  getCandles,
  addPortfolioPosition,
  updatePortfolioPosition,
  closePortfolioPosition,
  deletePortfolio,
  stressPortfolio,
  renamePortfolio,
} = vi.hoisted(() => ({
  listPortfolios: vi.fn(),
  createPortfolio: vi.fn(),
  getPortfolio: vi.fn(),
  valuePortfolio: vi.fn(),
  valuePortfolioRisk: vi.fn(),
  getCandles: vi.fn(),
  addPortfolioPosition: vi.fn(),
  updatePortfolioPosition: vi.fn(),
  closePortfolioPosition: vi.fn(),
  deletePortfolio: vi.fn(),
  stressPortfolio: vi.fn(),
  renamePortfolio: vi.fn(),
}));

vi.mock('../api/client', () => ({
  client: {
    listPortfolios,
    createPortfolio,
    getPortfolio,
    valuePortfolio,
    valuePortfolioRisk,
    getCandles,
    addPortfolioPosition,
    updatePortfolioPosition,
    closePortfolioPosition,
    deletePortfolio,
    stressPortfolio,
    renamePortfolio,
  },
}));

const portfolio = {
  id: 'pf-1',
  tenant_id: 'tenant-1',
  name: 'Spot book',
  created_at: '2026-12-01T00:00:00Z',
  updated_at: '2026-12-01T00:00:00Z',
};

const position = {
  id: 'pos-1',
  portfolio_id: 'pf-1',
  tenant_id: 'tenant-1',
  symbol: 'BTCUSDT',
  side: 'long' as const,
  quantity: 2,
  average_cost: 100,
  realized_pnl: 10,
  opened_at: '2026-12-01T00:00:00Z',
  closed_at: null,
  created_at: '2026-12-01T00:00:00Z',
  updated_at: '2026-12-01T00:00:00Z',
};

const valuation = {
  as_of_ms: 1_700_000_060_000,
  positions: [
    {
      symbol: 'BTCUSDT',
      side: 'long' as const,
      quantity: 2,
      average_cost: 100,
      price: 120,
      market_value: 240,
      cost_basis: 200,
      unrealized_pnl: 40,
      unrealized_pnl_pct: 20,
      allocation_pct: 100,
    },
  ],
  total_market_value: 240,
  total_cost_basis: 200,
  total_unrealized_pnl: 40,
  missing_symbols: [],
};

const candle = (open_time_ms: number, close: number) => ({
  open_time_ms,
  open: close,
  high: close,
  low: close,
  close,
  volume: 1,
});

const risk = {
  as_of_ms: 1_700_000_060_000,
  bars: 120,
  holdings: 1,
  top_holding_pct: 100,
  hhi: 1,
  var_95_pct: 2.5,
  var_95: 6,
  beta: 0.8,
  benchmark: 'BTCUSDT',
  missing_symbols: [],
};

beforeEach(() => {
  listPortfolios.mockReset().mockResolvedValue([portfolio]);
  createPortfolio.mockReset().mockResolvedValue({ id: 'pf-2' });
  getPortfolio.mockReset().mockResolvedValue({ ...portfolio, positions: [position] });
  valuePortfolio.mockReset().mockResolvedValue(valuation);
  valuePortfolioRisk.mockReset().mockResolvedValue(risk);
  renamePortfolio.mockReset().mockResolvedValue({ ...portfolio, name: 'Renamed' });
  getCandles.mockReset().mockResolvedValue({ candles: [candle(0, 100), candle(60_000, 120)] });
  addPortfolioPosition.mockReset().mockResolvedValue(position);
  updatePortfolioPosition.mockReset().mockResolvedValue(position);
  closePortfolioPosition.mockReset().mockResolvedValue(position);
  deletePortfolio.mockReset().mockResolvedValue(undefined);
  stressPortfolio.mockReset().mockResolvedValue({
    as_of_ms: 1_700_000_060_000,
    benchmark: 'BTCUSDT',
    benchmark_shock_pct: -20,
    positions: [],
    base_market_value: 240,
    stressed_market_value: 192,
    pnl: -48,
    pnl_pct: -20,
    missing_symbols: [],
  });
  vi.stubGlobal('confirm', vi.fn().mockReturnValue(true));
});

describe('Portfolio page', () => {
  it('renders the portfolio and its marked holdings', async () => {
    render(<PortfolioPage />);

    expect(await screen.findByRole('heading', { name: 'Spot book' })).toBeInTheDocument();
    const article = await screen.findByRole('article', { name: 'Position BTCUSDT long' });
    expect(within(article).getByText('240.00')).toBeInTheDocument();
    expect(valuePortfolio).toHaveBeenCalledWith([
      { symbol: 'BTCUSDT', side: 'long', quantity: 2, average_cost: 100 },
    ]);
    expect(valuePortfolioRisk).toHaveBeenCalledWith(
      [{ symbol: 'BTCUSDT', side: 'long', quantity: 2, average_cost: 100 }],
      { benchmark: 'BTCUSDT', interval: '1h', lookback: 120 },
    );
    const riskPanel = await screen.findByLabelText('Portfolio risk');
    expect(within(riskPanel).getByText('100.0%')).toBeInTheDocument();
    expect(within(riskPanel).getByText('2.50% (6.00)')).toBeInTheDocument();
    expect(within(riskPanel).getByText('0.80')).toBeInTheDocument();
    expect(screen.getByRole('img', { name: 'Portfolio equity sparkline' })).toBeInTheDocument();
  });

  it('creates a portfolio', async () => {
    const user = userEvent.setup();
    render(<PortfolioPage />);
    await screen.findByRole('heading', { name: 'Spot book' });

    await user.type(screen.getByRole('textbox', { name: 'New portfolio name' }), 'Long term');
    await user.click(screen.getByRole('button', { name: 'Create portfolio' }));

    await waitFor(() => expect(createPortfolio).toHaveBeenCalledWith('Long term'));
  });

  it('adds a position to the selected portfolio', async () => {
    const user = userEvent.setup();
    render(<PortfolioPage />);
    await screen.findByRole('article', { name: 'Position BTCUSDT long' });

    await user.type(screen.getByRole('textbox', { name: 'Symbol' }), 'ETHUSDT');
    await user.selectOptions(screen.getByRole('combobox', { name: 'Side' }), 'short');
    await user.type(screen.getByRole('textbox', { name: 'Quantity' }), '3');
    await user.type(screen.getByRole('textbox', { name: 'Entry price' }), '50');
    await user.click(screen.getByRole('button', { name: 'Add position' }));

    await waitFor(() =>
      expect(addPortfolioPosition).toHaveBeenCalledWith('pf-1', {
        symbol: 'ETHUSDT',
        side: 'short',
        quantity: 3,
        price: 50,
      }),
    );
  });

  it('closes a position at the mark by default', async () => {
    const user = userEvent.setup();
    render(<PortfolioPage />);
    await screen.findByRole('article', { name: 'Position BTCUSDT long' });

    await user.click(screen.getByRole('button', { name: 'Close BTCUSDT' }));
    await user.click(screen.getByRole('button', { name: 'Confirm close' }));

    await waitFor(() =>
      expect(closePortfolioPosition).toHaveBeenCalledWith('pf-1', 'pos-1', {
        quantity: 2,
        price: 120,
      }),
    );
  });

  it('saves an edited position', async () => {
    const user = userEvent.setup();
    render(<PortfolioPage />);
    await screen.findByRole('article', { name: 'Position BTCUSDT long' });

    const quantity = screen.getByRole('textbox', { name: 'Edit quantity' });
    await user.clear(quantity);
    await user.type(quantity, '4');
    await user.click(screen.getByRole('button', { name: 'Save BTCUSDT' }));

    await waitFor(() =>
      expect(updatePortfolioPosition).toHaveBeenCalledWith('pf-1', 'pos-1', {
        quantity: 4,
        average_cost: 100,
      }),
    );
  });

  it('renames a portfolio', async () => {
    const user = userEvent.setup();
    const prompt = vi.spyOn(window, 'prompt').mockReturnValue('Renamed');
    render(<PortfolioPage />);
    await screen.findByRole('heading', { name: 'Spot book' });

    await user.click(screen.getByRole('button', { name: 'Rename Spot book' }));

    await waitFor(() => expect(renamePortfolio).toHaveBeenCalledWith('pf-1', 'Renamed'));
    prompt.mockRestore();
  });

  it('deletes a portfolio after confirmation', async () => {
    const user = userEvent.setup();
    render(<PortfolioPage />);
    await screen.findByRole('heading', { name: 'Spot book' });

    await user.click(screen.getByRole('button', { name: 'Delete Spot book' }));

    expect(window.confirm).toHaveBeenCalled();
    await waitFor(() => expect(deletePortfolio).toHaveBeenCalledWith('pf-1'));
  });

  it('runs a stress test on open positions', async () => {
    const user = userEvent.setup();
    render(<PortfolioPage />);
    await screen.findByRole('article', { name: 'Position BTCUSDT long' });

    await user.click(screen.getByRole('button', { name: 'Run stress test' }));

    await waitFor(() =>
      expect(stressPortfolio).toHaveBeenCalledWith(
        [{ symbol: 'BTCUSDT', side: 'long', quantity: 2, average_cost: 120 }],
        { benchmark: 'BTCUSDT', benchmark_shock_pct: -20 },
      ),
    );
  });

  it('shows API errors', async () => {
    listPortfolios.mockRejectedValue(new Error('backend unavailable'));
    render(<PortfolioPage />);

    expect(await screen.findByRole('alert')).toHaveTextContent('backend unavailable');
  });
});
