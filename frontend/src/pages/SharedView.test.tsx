import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import SharedView from './SharedView';

const { publicShare } = vi.hoisted(() => ({ publicShare: vi.fn() }));
vi.mock('../api/client', () => ({ client: { publicShare } }));

const share = {
  id: 'share-1',
  target_type: 'watchlist',
  target_id: 'wl-1',
  title: 'Core assets',
  snapshot: { name: 'My book', symbols: ['BTCUSDT', 'ETHUSDT'] },
  created_at: '2026-12-19T00:00:00Z',
  expires_at: null,
};

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/share/:token" element={<SharedView />} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  publicShare.mockReset().mockResolvedValue(share);
});

describe('SharedView', () => {
  it('renders a shared watchlist snapshot without login', async () => {
    renderAt('/share/tok.sig');

    expect(await screen.findByRole('heading', { name: 'Core assets' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'My book' })).toBeInTheDocument();
    expect(screen.getByText('BTCUSDT')).toBeInTheDocument();
    expect(screen.getByText(/read-only/)).toBeInTheDocument();
    expect(publicShare).toHaveBeenCalledWith('tok.sig');
  });

  it('drops the page chrome in embed mode', async () => {
    renderAt('/share/tok.sig?embed=1');

    expect(await screen.findByRole('heading', { name: 'My book' })).toBeInTheDocument();
    expect(screen.queryByText(/read-only/)).not.toBeInTheDocument();
  });

  it('renders a generic snapshot as JSON', async () => {
    publicShare.mockResolvedValue({
      ...share,
      target_type: 'chart',
      title: 'Chart',
      snapshot: { symbol: 'BTCUSDT', interval: '1h' },
    });
    renderAt('/share/tok.sig');

    expect(await screen.findByText(/"symbol": "BTCUSDT"/)).toBeInTheDocument();
  });

  it('shows unavailable links as an error', async () => {
    publicShare.mockRejectedValue(new Error('share link not found'));
    renderAt('/share/gone');

    expect(await screen.findByRole('alert')).toHaveTextContent('share link not found');
  });
});
