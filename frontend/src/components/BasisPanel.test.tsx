import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import BasisPanel from './BasisPanel';

const { getBasis } = vi.hoisted(() => ({ getBasis: vi.fn() }));
vi.mock('../api/client', () => ({ client: { getBasis } }));

describe('BasisPanel', () => {
  beforeEach(() => { getBasis.mockReset(); });

  it('loads and renders basis stats', async () => {
    getBasis.mockResolvedValue({
      symbol_a: 'BTCUSDT', symbol_b: 'ETHUSDT', interval: '1h', from_ms: 0, to_ms: 1,
      points: [{ time_ms: 1, bps: 12.5, ratio: 20.1, close_a: 100, close_b: 99.875 }],
      summary: { current_bps: 12.5, mean_bps: 10, std_bps: 2, min_bps: 8, max_bps: 12.5, current_ratio: 20.1 },
    });
    render(<BasisPanel symbolA="BTCUSDT" symbolBDefault="ETHUSDT" interval="1h" />);
    await userEvent.click(screen.getByRole('button', { name: 'Load basis' }));
    expect(await screen.findByText(/Current/)).toBeInTheDocument();
    expect(getBasis).toHaveBeenCalled();
    expect(screen.getByRole('img', { name: 'Pair basis chart' })).toBeInTheDocument();
  });
});
