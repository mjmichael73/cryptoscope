import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import Watchlists from './Watchlists';

const { listWatchlists, listSymbols, createWatchlist, updateWatchlist, deleteWatchlist, searchAssets } = vi.hoisted(() => ({
  listWatchlists: vi.fn(),
  listSymbols: vi.fn(),
  createWatchlist: vi.fn(),
  updateWatchlist: vi.fn(),
  deleteWatchlist: vi.fn(),
  searchAssets: vi.fn(),
}));
vi.mock('../api/client', () => ({ client: { listWatchlists, listSymbols, createWatchlist, updateWatchlist, deleteWatchlist, searchAssets } }));

const watchlist = { id: 'wl-1', tenant_id: 'tenant-1', name: 'Core assets', symbols: ['BTCUSDT', 'ETHUSDT'], created_at: '2026-11-14T12:00:00Z' };

beforeEach(() => {
  listWatchlists.mockReset().mockResolvedValue([watchlist]);
  listSymbols.mockReset().mockResolvedValue({ symbols: ['BTCUSDT', 'ETHUSDT'] });
  createWatchlist.mockReset().mockResolvedValue({ id: 'wl-2' });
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
  vi.stubGlobal('confirm', vi.fn().mockReturnValue(true));
});

describe('Watchlists page', () => {
  it('renders fetched watchlists and their symbols', async () => {
    render(<Watchlists />);
    expect(await screen.findByRole('heading', { name: 'Core assets' })).toBeInTheDocument();
    expect(screen.getByText('BTCUSDT')).toBeInTheDocument();
    expect(screen.getByText('ETHUSDT')).toBeInTheDocument();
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
});
