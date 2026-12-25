import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import Watchlists from './Watchlists';

const { listWatchlists, listSymbols, createWatchlist, importWatchlist, updateWatchlist, deleteWatchlist, searchAssets, getCorrelation, getScreener, getAlertCoverage } = vi.hoisted(() => ({
  listWatchlists: vi.fn(),
  listSymbols: vi.fn(),
  createWatchlist: vi.fn(),
  importWatchlist: vi.fn(),
  updateWatchlist: vi.fn(),
  deleteWatchlist: vi.fn(),
  searchAssets: vi.fn(),
  getCorrelation: vi.fn(),
  getScreener: vi.fn(),
  getAlertCoverage: vi.fn(),
}));
vi.mock('../api/client', () => ({ client: { listWatchlists, listSymbols, createWatchlist, importWatchlist, updateWatchlist, deleteWatchlist, searchAssets, getCorrelation, getScreener, getAlertCoverage } }));

const watchlist = { id: 'wl-1', tenant_id: 'tenant-1', name: 'Core assets', symbols: ['BTCUSDT', 'ETHUSDT'], created_at: '2026-11-14T12:00:00Z' };

const correlation = (pairs: { a: string; b: string; correlation: number | null }[]) => ({
  interval: '1h',
  from_ms: 0,
  to_ms: 1000,
  benchmark: 'BTCUSDT',
  min_bars: 20,
  symbols: ['BTCUSDT', 'ETHUSDT'],
  pairs: pairs.map((pair) => ({ ...pair, overlap: 30 })),
  relative_strength: [],
  clusters: [],
});

beforeEach(() => {
  listWatchlists.mockReset().mockResolvedValue([watchlist]);
  listSymbols.mockReset().mockResolvedValue({ symbols: ['BTCUSDT', 'ETHUSDT'] });
  createWatchlist.mockReset().mockResolvedValue({ id: 'wl-2' });
  importWatchlist.mockReset().mockResolvedValue({ id: 'wl-3' });
  updateWatchlist.mockReset().mockResolvedValue(watchlist);
  deleteWatchlist.mockReset().mockResolvedValue(undefined);
  searchAssets.mockReset().mockResolvedValue({
    coins: [
      {
        id: 'bitcoin',
        name: 'Bitcoin',
        symbol: 'BTC',
        market_cap_rank: 1,
        pairs: ['BTCUSDT', 'SOLUSDT'],
      },
    ],
  });
  getCorrelation.mockReset().mockResolvedValue(correlation([]));
  getScreener.mockReset().mockResolvedValue({ rows: [] });
  getAlertCoverage.mockReset().mockResolvedValue({
    now_ms: 1_700_000_000_000,
    rows: [
      {
        symbol: 'BTCUSDT', active_rules: 1, snoozed_rules: 0, paused_rules: 0,
        total_rules: 1, covered: true, last_trigger_ms: null, next_snooze_ms: null,
      },
      {
        symbol: 'ETHUSDT', active_rules: 0, snoozed_rules: 1, paused_rules: 0,
        total_rules: 1, covered: false, last_trigger_ms: null, next_snooze_ms: null,
      },
    ],
  });
  vi.stubGlobal('confirm', vi.fn().mockReturnValue(true));
});

describe('Watchlists page', () => {
  it('renders fetched watchlists and their symbols', async () => {
    render(<Watchlists />);
    expect(await screen.findByRole('heading', { name: 'Core assets' })).toBeInTheDocument();
    expect(screen.getAllByText('BTCUSDT').length).toBeGreaterThan(0);
    expect(screen.getAllByText('ETHUSDT').length).toBeGreaterThan(0);
    expect(listWatchlists).toHaveBeenCalledTimes(1);
  });

  it('creates a watchlist and reloads the list', async () => {
    const user = userEvent.setup();
    render(<Watchlists />);
    await screen.findByRole('heading', { name: 'Core assets' });
    await user.type(screen.getByRole('textbox', { name: 'Name' }), 'Long term');
    await user.type(
      screen.getByRole('textbox', { name: 'Find cryptocurrency or token search' }),
      'bit',
    );
    await user.click(screen.getByRole('button', { name: 'Search' }));
    await user.click(await screen.findByRole('checkbox', { name: 'BTCUSDT' }));
    await user.click(screen.getByRole('button', { name: 'Create Watchlist' }));
    await waitFor(() => expect(createWatchlist).toHaveBeenCalledWith('Long term', ['BTCUSDT']));
    await waitFor(() => expect(listWatchlists).toHaveBeenCalledTimes(2));
  });

  it('edits a watchlist name and symbols', async () => {
    const user = userEvent.setup();
    render(<Watchlists />);
    await screen.findByRole('heading', { name: 'Core assets' });
    await user.click(screen.getByRole('button', { name: 'Edit Core assets' }));
    const editForm = screen.getByRole('button', { name: 'Save changes' }).closest('article') as HTMLElement;
    await user.clear(screen.getByRole('textbox', { name: 'Edit name for Core assets' }));
    await user.type(screen.getByRole('textbox', { name: 'Edit name for Core assets' }), 'Core + DeFi');
    await user.click(screen.getByRole('button', { name: 'Remove ETHUSDT' }));
    await user.type(
      within(editForm).getByRole('textbox', { name: 'Find cryptocurrency or token search' }),
      'sol',
    );
    await user.click(within(editForm).getByRole('button', { name: 'Search' }));
    await user.click(await within(editForm).findByRole('checkbox', { name: 'SOLUSDT' }));
    await user.click(screen.getByRole('button', { name: 'Save changes' }));
    await waitFor(() =>
      expect(updateWatchlist).toHaveBeenCalledWith('wl-1', 'Core + DeFi', ['BTCUSDT', 'SOLUSDT']),
    );
  });

  it('deletes a watchlist after confirmation', async () => {
    const user = userEvent.setup();
    render(<Watchlists />);
    await screen.findByRole('heading', { name: 'Core assets' });
    await user.click(screen.getByRole('button', { name: 'Delete Core assets' }));
    expect(window.confirm).toHaveBeenCalled();
    expect(deleteWatchlist).toHaveBeenCalledWith('wl-1');
  });

  it('shows API errors', async () => {
    listWatchlists.mockRejectedValue(new Error('backend unavailable'));
    render(<Watchlists />);
    expect(await screen.findByText('backend unavailable')).toBeInTheDocument();
  });

  it('warns when watched symbols move together', async () => {
    getCorrelation.mockResolvedValue(
      correlation([{ a: 'BTCUSDT', b: 'ETHUSDT', correlation: 0.92 }]),
    );
    render(<Watchlists />);

    expect(
      await screen.findByText(/Concentration risk: BTCUSDT and ETHUSDT moved together at 0\.92/),
    ).toBeInTheDocument();
  });

  it('stays quiet below the concentration threshold', async () => {
    getCorrelation.mockResolvedValue(
      correlation([{ a: 'BTCUSDT', b: 'ETHUSDT', correlation: 0.4 }]),
    );
    render(<Watchlists />);

    await waitFor(() => expect(getCorrelation).toHaveBeenCalled());
    expect(screen.queryByText(/Concentration risk/)).not.toBeInTheDocument();
  });

  it('keeps the watchlist usable when the correlation read fails', async () => {
    getCorrelation.mockRejectedValue(new Error('correlation down'));
    render(<Watchlists />);

    expect(await screen.findByRole('heading', { name: 'Core assets' })).toBeInTheDocument();
    await waitFor(() => expect(getCorrelation).toHaveBeenCalled());
    expect(screen.queryByText(/Concentration risk/)).not.toBeInTheDocument();
    expect(screen.queryByText('correlation down')).not.toBeInTheDocument();
  });

  it('imports a watchlist from pasted JSON content', async () => {
    const user = userEvent.setup();
    render(<Watchlists />);
    await screen.findByRole('heading', { name: 'Core assets' });

    await user.click(screen.getByRole('button', { name: 'Import from CSV or JSON' }));
    fireEvent.change(screen.getByLabelText('Watchlist CSV or JSON content'), {
      target: { value: '{"name": "Majors", "symbols": ["BTCUSDT"]}' },
    });
    await user.click(screen.getByRole('button', { name: 'Import Watchlist' }));

    expect(await screen.findByText(/Watchlist imported/)).toBeInTheDocument();
    expect(importWatchlist).toHaveBeenCalledWith(
      '{"name": "Majors", "symbols": ["BTCUSDT"]}',
      undefined,
      'auto',
    );
  });

  it('shows alert coverage for watchlist symbols', async () => {
    render(<Watchlists />);
    expect(await screen.findByRole('heading', { name: 'Alert coverage' })).toBeInTheDocument();
    expect(getAlertCoverage).toHaveBeenCalledWith(['BTCUSDT', 'ETHUSDT']);
    expect(await screen.findByText('Uncovered')).toBeInTheDocument();
    expect(screen.getByText('Covered')).toBeInTheDocument();
  });
});
