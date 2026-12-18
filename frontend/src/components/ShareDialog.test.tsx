import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import ShareDialog from './ShareDialog';

const { createShareLink } = vi.hoisted(() => ({ createShareLink: vi.fn() }));
vi.mock('../api/client', () => ({ client: { createShareLink } }));

beforeEach(() => {
  createShareLink.mockReset().mockResolvedValue({
    id: 'share-1',
    target_type: 'watchlist',
    target_id: 'wl-1',
    title: 'Core assets',
    token: 'share-1.sig',
    path: '/share/share-1.sig',
    created_at: '2026-12-19T00:00:00Z',
    expires_at: null,
    revoked_at: null,
  });
});

describe('ShareDialog', () => {
  it('creates a link from the snapshot and shows it', async () => {
    const user = userEvent.setup();
    render(
      <ShareDialog
        targetType="watchlist"
        targetId="wl-1"
        defaultTitle="Core assets"
        snapshot={{ name: 'Core assets', symbols: ['BTCUSDT'] }}
        onClose={vi.fn()}
      />,
    );

    await user.click(screen.getByRole('button', { name: 'Create link' }));

    await waitFor(() =>
      expect(createShareLink).toHaveBeenCalledWith({
        target_type: 'watchlist',
        target_id: 'wl-1',
        title: 'Core assets',
        snapshot: { name: 'Core assets', symbols: ['BTCUSDT'] },
        expires_in_days: 7,
      }),
    );
    const link = await screen.findByRole('textbox', { name: 'Share link' });
    expect((link as HTMLInputElement).value).toContain('/share/share-1.sig');
  });

  it('can create a link that never expires', async () => {
    const user = userEvent.setup();
    render(
      <ShareDialog
        targetType="chart"
        defaultTitle="Chart"
        snapshot={{}}
        onClose={vi.fn()}
      />,
    );

    await user.selectOptions(screen.getByRole('combobox', { name: 'Expires' }), 'never');
    await user.click(screen.getByRole('button', { name: 'Create link' }));

    await waitFor(() =>
      expect(createShareLink).toHaveBeenCalledWith(
        expect.objectContaining({ expires_in_days: null }),
      ),
    );
  });

  it('shows API errors', async () => {
    const user = userEvent.setup();
    createShareLink.mockRejectedValue(new Error('share limit reached'));
    render(
      <ShareDialog targetType="chart" defaultTitle="Chart" snapshot={{}} onClose={vi.fn()} />,
    );

    await user.click(screen.getByRole('button', { name: 'Create link' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('share limit reached');
  });
});
