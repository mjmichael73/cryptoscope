import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import PositionSizingPanel from './PositionSizingPanel';

const { positionSizing } = vi.hoisted(() => ({ positionSizing: vi.fn() }));
vi.mock('../api/client', () => ({ client: { positionSizing } }));

describe('PositionSizingPanel', () => {
  beforeEach(() => { positionSizing.mockReset(); });

  it('calculates and renders size, stop, and R targets', async () => {
    positionSizing.mockResolvedValue({
      symbol: 'BTCUSDT', interval: '1h', side: 'long', latest_close: 100, latest_time_ms: 1,
      atr: 2, stop_source: 'atr', stop_distance: 4, stop_distance_pct: 4, stop_price: 96,
      equity: 10000, risk_pct: 1, requested_risk: 100, risk_amount: 100, quantity: 25,
      notional: 2500, capped: false,
      targets: [
        { r_multiple: 1, price: 104 },
        { r_multiple: 2, price: 108 },
        { r_multiple: 3, price: 112 },
      ],
    });
    render(<PositionSizingPanel />);
    await userEvent.click(screen.getByRole('button', { name: 'Calculate' }));
    expect(await screen.findByText('25.000000')).toBeInTheDocument();
    expect(positionSizing).toHaveBeenCalledWith(expect.objectContaining({
      symbol: 'BTCUSDT', equity: 10000, risk_pct: 1, side: 'long',
    }));
    expect(screen.getByText(/96.00 \(4.00%\)/)).toBeInTheDocument();
    expect(screen.getByText('104.00')).toBeInTheDocument();
  });

  it('shows server validation errors', async () => {
    positionSizing.mockRejectedValue(new Error('not enough candles'));
    render(<PositionSizingPanel />);
    await userEvent.click(screen.getByRole('button', { name: 'Calculate' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('not enough candles');
  });
});
