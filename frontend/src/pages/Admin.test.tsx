import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { BackfillJob } from '../types';
import Admin from './Admin';

const {
  createBackfillJob,
  listBackfillJobs,
  listSymbols,
  cancelBackfillJob,
  retryBackfillJob,
  listAdminMarketSymbols,
  searchAdminMarketPairs,
  addAdminMarketSymbol,
  auth,
} =
  vi.hoisted(() => ({
    createBackfillJob: vi.fn(),
    listBackfillJobs: vi.fn(),
    listSymbols: vi.fn(),
    cancelBackfillJob: vi.fn(),
    retryBackfillJob: vi.fn(),
    listAdminMarketSymbols: vi.fn(),
    searchAdminMarketPairs: vi.fn(),
    addAdminMarketSymbol: vi.fn(),
    auth: { isAdmin: true },
  }));
vi.mock('../api/client', () => ({
  client: {
    createBackfillJob,
    listBackfillJobs,
    listSymbols,
    cancelBackfillJob,
    retryBackfillJob,
    listAdminMarketSymbols,
    searchAdminMarketPairs,
    addAdminMarketSymbol,
  },
}));
vi.mock('../auth/AuthContext', () => ({ useAuth: () => auth }));

function job(overrides: Partial<BackfillJob> = {}): BackfillJob {
  return {
    id: '33333333-3333-3333-3333-333333333333',
    tenant_id: 'tenant-1',
    symbol: 'BTCUSDT',
    interval: '1m',
    from_ms: 1_699_971_200_000,
    to_ms: 1_700_000_000_000,
    status: 'pending',
    imported: 0,
    stored: 0,
    error: null,
    created_at: '2026-11-27T12:00:00Z',
    started_at: null,
    finished_at: null,
    ...overrides,
  };
}

beforeEach(() => {
  auth.isAdmin = true;
  createBackfillJob.mockReset();
  listBackfillJobs.mockReset().mockResolvedValue([]);
  listSymbols.mockReset().mockResolvedValue({ symbols: ['BTCUSDT', 'ETHUSDT', 'SOLUSDT'] });
  cancelBackfillJob.mockReset();
  retryBackfillJob.mockReset();
  listAdminMarketSymbols.mockReset().mockResolvedValue({ symbols: [] });
  searchAdminMarketPairs.mockReset().mockResolvedValue({ coins: [] });
  addAdminMarketSymbol.mockReset();
  vi.stubGlobal('confirm', vi.fn().mockReturnValue(true));
});

function renderPage() {
  return render(
    <MemoryRouter>
      <Admin />
    </MemoryRouter>,
  );
}

describe('Admin page', () => {
  it('queues a job and shows its final status with counts', async () => {
    const user = userEvent.setup();
    createBackfillJob.mockResolvedValue(job({ symbol: 'ETHUSDT', interval: '5m' }));
    listBackfillJobs.mockResolvedValue([
      job({ symbol: 'ETHUSDT', interval: '5m', status: 'succeeded', imported: 480, stored: 480 }),
    ]);
    renderPage();

    await screen.findByRole('option', { name: 'BTCUSDT' });
    await user.selectOptions(screen.getByLabelText('Symbol'), 'ETHUSDT');
    await user.selectOptions(screen.getByLabelText('Interval'), '5m');
    const days = screen.getByLabelText('Lookback (days)');
    await user.clear(days);
    await user.type(days, '2');
    await user.click(screen.getByRole('button', { name: 'Queue backfill' }));

    expect(createBackfillJob).toHaveBeenCalledWith({
      symbol: 'ETHUSDT',
      interval: '5m',
      days: 2,
    });
    expect(await screen.findByRole('status')).toHaveTextContent(
      'Backfill queued for ETHUSDT 5m',
    );
    const row = screen.getByText('succeeded').closest('tr');
    expect(row).not.toBeNull();
    expect(within(row as HTMLElement).getAllByText('480')).toHaveLength(2);
  });

  it('renders recent jobs fetched from the server', async () => {
    listBackfillJobs.mockResolvedValue([
      job({ id: 'job-pending', status: 'pending' }),
      job({
        id: 'job-failed',
        symbol: 'SOLUSDT',
        status: 'failed',
        error: 'query service unavailable',
      }),
    ]);
    renderPage();

    expect(await screen.findByText('pending')).toBeInTheDocument();
    expect(screen.getByText('failed')).toBeInTheDocument();
    expect(screen.getByText('query service unavailable')).toBeInTheDocument();
  });

  it('cancels an active job after confirmation', async () => {
    const user = userEvent.setup();
    const running = job({ id: 'job-running', status: 'running' });
    listBackfillJobs.mockResolvedValue([running]);
    cancelBackfillJob.mockResolvedValue(job({ id: 'job-running', status: 'cancelled' }));
    renderPage();

    expect(await screen.findByText('running')).toBeInTheDocument();
    await user.click(
      screen.getByRole('button', { name: 'Cancel backfill job for BTCUSDT' }),
    );

    expect(window.confirm).toHaveBeenCalled();
    expect(cancelBackfillJob).toHaveBeenCalledWith('job-running');
    await waitFor(() => expect(listBackfillJobs.mock.calls.length).toBeGreaterThanOrEqual(2));
  });

  it('does not offer cancel for finished jobs', async () => {
    listBackfillJobs.mockResolvedValue([job({ status: 'succeeded' })]);
    renderPage();

    expect(await screen.findByText('succeeded')).toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: 'Cancel backfill job for BTCUSDT' }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: 'Retry backfill job for BTCUSDT' }),
    ).not.toBeInTheDocument();
  });

  it('re-queues a failed job', async () => {
    const user = userEvent.setup();
    const failed = job({ id: 'job-failed', status: 'failed', error: 'query-service 503' });
    listBackfillJobs.mockResolvedValue([failed]);
    retryBackfillJob.mockResolvedValue(job({ id: 'job-failed', status: 'pending' }));
    renderPage();

    await user.click(
      await screen.findByRole('button', { name: 'Retry backfill job for BTCUSDT' }),
    );

    expect(retryBackfillJob).toHaveBeenCalledWith('job-failed');
    await waitFor(() => expect(listBackfillJobs.mock.calls.length).toBeGreaterThanOrEqual(2));
    expect(screen.getByText(/queued again/)).toBeInTheDocument();
  });

  it('polls while a job is active', async () => {
    listBackfillJobs.mockResolvedValue([job({ status: 'running' })]);
    renderPage();

    await screen.findByText('running');
    await waitFor(
      () => expect(listBackfillJobs.mock.calls.length).toBeGreaterThanOrEqual(2),
      { timeout: 3000 },
    );
  });

  it('rejects an out-of-range lookback without queueing a job', async () => {
    const user = userEvent.setup();
    renderPage();

    await screen.findByRole('option', { name: 'BTCUSDT' });
    const days = screen.getByLabelText('Lookback (days)');
    await user.clear(days);
    await user.type(days, '91');
    await user.click(screen.getByRole('button', { name: 'Queue backfill' }));

    expect(createBackfillJob).not.toHaveBeenCalled();
    expect(screen.getByRole('alert')).toHaveTextContent('Days must be a whole number between 1 and 1 for 1m');
  });

  it('shows the API error when the job cannot be queued', async () => {
    const user = userEvent.setup();
    createBackfillJob.mockRejectedValue(new Error('alert service rejected the backfill'));
    renderPage();

    await screen.findByRole('option', { name: 'BTCUSDT' });
    await user.click(screen.getByRole('button', { name: 'Queue backfill' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('alert service rejected the backfill');
  });

  it('does not render the form for non-admins', () => {
    auth.isAdmin = false;
    renderPage();

    expect(screen.queryByRole('button', { name: 'Queue backfill' })).not.toBeInTheDocument();
    expect(listBackfillJobs).not.toHaveBeenCalled();
  });
});
