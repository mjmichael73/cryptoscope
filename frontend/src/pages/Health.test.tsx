import { render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import Health from './Health';
import { client } from '../api/client';

beforeEach(() => {
  vi.spyOn(client, 'health').mockResolvedValue({ status: 'ok' });
  vi.spyOn(client, 'listSymbols').mockResolvedValue({ symbols: ['BTCUSDT', 'ETHUSDT'] });
  vi.spyOn(client, 'alertHealth').mockResolvedValue({ status: 'ok' });
  vi.spyOn(client, 'commandHealth').mockResolvedValue({ status: 'ok' });
});

afterEach(() => vi.restoreAllMocks());

describe('Health', () => {
  it('reports every service healthy', async () => {
    render(<Health />);

    expect(await screen.findByText('All Systems Operational')).toBeInTheDocument();
    expect(screen.getByText('ok (2 symbols)')).toBeInTheDocument();
  });

  it('marks unreachable services', async () => {
    vi.mocked(client.health).mockRejectedValue(new Error('down'));
    vi.mocked(client.listSymbols).mockRejectedValue(new Error('down'));
    vi.mocked(client.alertHealth).mockRejectedValue(new Error('down'));
    vi.mocked(client.commandHealth).mockRejectedValue(new Error('down'));

    render(<Health />);

    expect(await screen.findByText('Issues Detected')).toBeInTheDocument();
    expect(screen.getAllByText('unreachable')).toHaveLength(4);
  });
});
