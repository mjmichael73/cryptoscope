import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import Radar from './Radar';

const { streamAnomalies, createAlertRule } = vi.hoisted(() => ({
  streamAnomalies: vi.fn(),
  createAlertRule: vi.fn(),
}));
vi.mock('../api/client', () => ({ client: { streamAnomalies, createAlertRule } }));

const hit = {
  symbol: 'BTCUSDT',
  kind: 'volume_spike' as const,
  open_time_ms: 1_700_000_000_000,
  price: 100,
  value: 50,
  mean: 10,
  stddev: 2,
  score: 3.2,
  severity: 'high' as const,
};

beforeEach(() => {
  streamAnomalies.mockReset().mockImplementation(async (_params, onHit) => {
    onHit(hit);
  });
  createAlertRule.mockReset().mockResolvedValue({ id: 'rule-1' });
});

describe('Radar page', () => {
  it('renders hits streamed from the gateway', async () => {
    render(<Radar />);

    const article = await screen.findByRole('article', { name: 'Anomaly BTCUSDT volume_spike' });
    expect(article).toBeInTheDocument();
    expect(screen.getByText('Volume spike')).toBeInTheDocument();
    expect(screen.getByText('live')).toBeInTheDocument();
    expect(streamAnomalies).toHaveBeenCalledWith(
      expect.objectContaining({ interval: '1h', sigma: 2.5, benchmark: 'BTCUSDT' }),
      expect.any(Function),
      expect.anything(),
    );
  });

  it('shows a repeated hit once', async () => {
    streamAnomalies.mockImplementation(async (_params, onHit) => {
      onHit(hit);
      onHit(hit);
    });
    render(<Radar />);

    await screen.findByRole('article', { name: 'Anomaly BTCUSDT volume_spike' });
    expect(screen.getAllByRole('article')).toHaveLength(1);
  });

  it('restarts the stream with applied filters', async () => {
    const user = userEvent.setup();
    render(<Radar />);
    await screen.findByRole('article', { name: 'Anomaly BTCUSDT volume_spike' });

    await user.selectOptions(screen.getByRole('combobox', { name: 'Interval' }), '5m');
    const sigma = screen.getByRole('textbox', { name: 'Sigma' });
    await user.clear(sigma);
    await user.type(sigma, '3');
    await user.click(screen.getByRole('button', { name: 'Apply filters' }));

    expect(streamAnomalies).toHaveBeenLastCalledWith(
      expect.objectContaining({ interval: '5m', sigma: 3 }),
      expect.any(Function),
      expect.anything(),
    );
  });

  it('creates an alert from a hit', async () => {
    const user = userEvent.setup();
    render(<Radar />);
    await screen.findByRole('article', { name: 'Anomaly BTCUSDT volume_spike' });

    await user.click(screen.getByRole('button', { name: 'Create alert for BTCUSDT volume_spike' }));
    const threshold = screen.getByRole('textbox', { name: 'Threshold' });
    await user.clear(threshold);
    await user.type(threshold, '120');
    await user.click(screen.getByRole('button', { name: 'Confirm alert' }));

    await waitFor(() =>
      expect(createAlertRule).toHaveBeenCalledWith({
        symbol: 'BTCUSDT',
        comparator: 'above',
        threshold: 120,
        interval: '1h',
      }),
    );
    expect(await screen.findByText(/Alert created for BTCUSDT/)).toBeInTheDocument();
  });

  it('shows stream errors', async () => {
    streamAnomalies.mockRejectedValue(new Error('radar unavailable'));
    render(<Radar />);

    expect(await screen.findByRole('alert')).toHaveTextContent('radar unavailable');
  });
});
