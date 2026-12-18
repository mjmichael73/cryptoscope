import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import MarketDigestPanel from './MarketDigestPanel';

const { getMarketDigestSettings, saveMarketDigestSettings, listMarketDigests, getMarketDigest } =
  vi.hoisted(() => ({
    getMarketDigestSettings: vi.fn(),
    saveMarketDigestSettings: vi.fn(),
    listMarketDigests: vi.fn(),
    getMarketDigest: vi.fn(),
  }));

vi.mock('../api/client', () => ({
  client: { getMarketDigestSettings, saveMarketDigestSettings, listMarketDigests, getMarketDigest },
}));

const report = {
  id: 'd-1',
  digest_date: '2026-12-19',
  status: 'sent',
  created_at: '2026-12-19T08:00:00Z',
};

beforeEach(() => {
  getMarketDigestSettings.mockReset().mockResolvedValue({ enabled: false, hour: 8 });
  saveMarketDigestSettings.mockReset().mockImplementation(async (input) => input);
  listMarketDigests.mockReset().mockResolvedValue([report]);
  getMarketDigest
    .mockReset()
    .mockResolvedValue({ ...report, content: 'Market digest for 2026-12-19' });
  URL.createObjectURL = vi.fn(() => 'blob:digest') as unknown as typeof URL.createObjectURL;
  URL.revokeObjectURL = vi.fn() as unknown as typeof URL.revokeObjectURL;
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
});

describe('MarketDigestPanel', () => {
  it('renders the schedule and the stored digests', async () => {
    render(<MarketDigestPanel />);

    const toggle = await screen.findByRole('checkbox', { name: 'Daily market digest' });
    expect(toggle).not.toBeChecked();
    expect(screen.getByRole('combobox', { name: 'Delivery hour (local)' })).toHaveValue('8');
    expect(screen.getByText('2026-12-19')).toBeInTheDocument();
  });

  it('saves the opt-in schedule', async () => {
    const user = userEvent.setup();
    render(<MarketDigestPanel />);
    const toggle = await screen.findByRole('checkbox', { name: 'Daily market digest' });

    await user.click(toggle);
    await user.selectOptions(
      screen.getByRole('combobox', { name: 'Delivery hour (local)' }),
      '21',
    );
    await user.click(screen.getByRole('button', { name: 'Save schedule' }));

    await waitFor(() =>
      expect(saveMarketDigestSettings).toHaveBeenCalledWith({ enabled: true, hour: 21 }),
    );
    expect(await screen.findByRole('status')).toHaveTextContent('Digest schedule saved');
  });

  it('downloads a stored digest', async () => {
    const user = userEvent.setup();
    render(<MarketDigestPanel />);

    await user.click(
      await screen.findByRole('button', { name: 'Download digest 2026-12-19' }),
    );

    await waitFor(() => expect(getMarketDigest).toHaveBeenCalledWith('d-1'));
    expect(URL.createObjectURL).toHaveBeenCalled();
  });

  it('shows API errors', async () => {
    listMarketDigests.mockRejectedValue(new Error('digests unavailable'));
    render(<MarketDigestPanel />);

    expect(await screen.findByRole('alert')).toHaveTextContent('digests unavailable');
  });
});
