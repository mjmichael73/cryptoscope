import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import NotesPanel from './NotesPanel';
import type { ChartNote } from '../types';

const { createChartNote, deleteChartNote } = vi.hoisted(() => ({
  createChartNote: vi.fn(),
  deleteChartNote: vi.fn(),
}));

vi.mock('../api/client', () => ({ client: { createChartNote, deleteChartNote } }));

function note(overrides: Partial<ChartNote> = {}): ChartNote {
  return {
    id: 'note-1',
    tenant_id: 'tenant-1',
    symbol: 'BTCUSDT',
    interval: '1m',
    open_time_ms: 60_000,
    price: 50_000,
    note: 'Retest held',
    tag: 'setup',
    created_at: '2026-12-15T00:00:00Z',
    updated_at: '2026-12-15T00:00:00Z',
    ...overrides,
  };
}

const ANCHOR = { open_time_ms: 120_000, price: 51_000 };

beforeEach(() => {
  createChartNote.mockReset().mockResolvedValue({ id: 'note-new' });
  deleteChartNote.mockReset().mockResolvedValue(undefined);
});

describe('NotesPanel', () => {
  it('lists the series notes with their anchor, price, and tag', () => {
    render(
      <NotesPanel
        symbol="BTCUSDT"
        interval="1m"
        notes={[note()]}
        anchor={ANCHOR}
        onChanged={vi.fn()}
      />,
    );

    expect(screen.getByText('Retest held')).toBeInTheDocument();
    expect(screen.getByText('@ 50000')).toBeInTheDocument();
    expect(screen.getByText('setup')).toBeInTheDocument();
  });

  it('shows an empty state without notes', () => {
    render(
      <NotesPanel
        symbol="BTCUSDT"
        interval="1m"
        notes={[]}
        anchor={ANCHOR}
        onChanged={vi.fn()}
      />,
    );

    expect(screen.getByText('No notes for this series yet.')).toBeInTheDocument();
  });

  it('adds a note at the anchor and refreshes', async () => {
    const user = userEvent.setup();
    const onChanged = vi.fn().mockResolvedValue(undefined);
    render(
      <NotesPanel
        symbol="BTCUSDT"
        interval="1m"
        notes={[]}
        anchor={ANCHOR}
        onChanged={onChanged}
      />,
    );

    await user.type(screen.getByLabelText('Note'), 'Broke resistance');
    await user.type(screen.getByLabelText('Tag'), 'Breakout');
    await user.click(screen.getByRole('button', { name: 'Add note' }));

    await waitFor(() =>
      expect(createChartNote).toHaveBeenCalledWith({
        symbol: 'BTCUSDT',
        interval: '1m',
        open_time_ms: 120_000,
        price: 51_000,
        note: 'Broke resistance',
        tag: 'Breakout',
      }),
    );
    expect(onChanged).toHaveBeenCalled();
    expect(screen.getByLabelText('Note')).toHaveValue('');
  });

  it('cannot add before a candle is loaded', () => {
    render(
      <NotesPanel
        symbol="BTCUSDT"
        interval="1m"
        notes={[]}
        anchor={null}
        onChanged={vi.fn()}
      />,
    );

    expect(screen.getByText('Waiting for candle data…')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Add note' })).toBeDisabled();
  });

  it('deletes a note and refreshes', async () => {
    const user = userEvent.setup();
    const onChanged = vi.fn().mockResolvedValue(undefined);
    render(
      <NotesPanel
        symbol="BTCUSDT"
        interval="1m"
        notes={[note()]}
        anchor={ANCHOR}
        onChanged={onChanged}
      />,
    );

    await user.click(screen.getByRole('button', { name: /Delete note from/ }));

    await waitFor(() => expect(deleteChartNote).toHaveBeenCalledWith('note-1'));
    expect(onChanged).toHaveBeenCalled();
  });

  it('surfaces a failed write', async () => {
    const user = userEvent.setup();
    createChartNote.mockRejectedValue(new Error('command-service unavailable'));
    render(
      <NotesPanel
        symbol="BTCUSDT"
        interval="1m"
        notes={[]}
        anchor={ANCHOR}
        onChanged={vi.fn()}
      />,
    );

    await user.type(screen.getByLabelText('Note'), 'Will fail');
    await user.click(screen.getByRole('button', { name: 'Add note' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('command-service unavailable');
  });
});
