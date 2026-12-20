import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import Copilot from './Copilot';
import type { CopilotStreamEvent } from '../types';

const {
  listCopilotConversations,
  listCopilotMessages,
  listCopilotDrafts,
  createCopilotConversation,
  sendCopilotMessageStream,
  confirmCopilotDraft,
  cancelCopilotDraft,
} = vi.hoisted(() => ({
  listCopilotConversations: vi.fn(),
  listCopilotMessages: vi.fn(),
  listCopilotDrafts: vi.fn(),
  createCopilotConversation: vi.fn(),
  sendCopilotMessageStream: vi.fn(),
  confirmCopilotDraft: vi.fn(),
  cancelCopilotDraft: vi.fn(),
}));

vi.mock('../api/client', () => ({
  client: {
    listCopilotConversations,
    listCopilotMessages,
    listCopilotDrafts,
    createCopilotConversation,
    sendCopilotMessageStream,
    confirmCopilotDraft,
    cancelCopilotDraft,
  },
}));

const conversation = { id: 'c1', title: 'BTC chat', created_at: '', updated_at: '' };

const message = (
  id: string,
  role: 'user' | 'assistant',
  content: string,
  tool: {
    tool: string;
    path: string;
    params: Record<string, string>;
    draft_id?: string;
  } | null = null,
) => ({ id, role, content, tool, created_at: '2026-12-14T00:00:00Z' });

const draft = (id: string, status = 'pending') => ({
  id,
  conversation_id: 'c1',
  kind: 'draft_alert_rule',
  payload: { symbol: 'BTCUSDT', comparator: 'gt', threshold: 100000, interval: '1m' },
  status,
  summary: 'Create alert rule: BTCUSDT gt 100000 on 1m',
  created_at: '',
  updated_at: '',
});

/** Emit a scripted SSE turn through the callback the page passes in. */
const stream = (events: CopilotStreamEvent[]) =>
  sendCopilotMessageStream.mockImplementation(
    async (
      _conversationId: string,
      _content: string,
      onEvent: (event: CopilotStreamEvent) => void,
    ) => {
      events.forEach(onEvent);
    },
  );

beforeEach(() => {
  listCopilotConversations.mockReset().mockResolvedValue([conversation]);
  listCopilotMessages
    .mockReset()
    .mockResolvedValue([
      message('m1', 'user', 'What is the price?'),
      message('m2', 'assistant', 'Last close was 100.', {
        tool: 'candles',
        path: '/v1/candles',
        params: { symbol: 'BTCUSDT' },
      }),
    ]);
  listCopilotDrafts.mockReset().mockResolvedValue([]);
  createCopilotConversation.mockReset().mockResolvedValue({ id: 'c2' });
  sendCopilotMessageStream.mockReset();
  stream([
    { type: 'status', stage: 'planning' },
    {
      type: 'tool',
      tool: { tool: 'indicator', path: '/v1/indicators', params: { symbol: 'BTCUSDT' } },
    },
    { type: 'answer', text: 'RSI is 42.' },
    {
      type: 'done',
      message: message('m3', 'assistant', 'RSI is 42.', {
        tool: 'indicator',
        path: '/v1/indicators',
        params: { symbol: 'BTCUSDT' },
      }),
      tool: { tool: 'indicator', path: '/v1/indicators', params: { symbol: 'BTCUSDT' } },
      draft: null,
    },
  ]);
  confirmCopilotDraft
    .mockReset()
    .mockResolvedValue({ draft_id: 'd1', kind: 'draft_alert_rule', status: 'confirmed', resource_id: 'r1' });
  cancelCopilotDraft.mockReset().mockResolvedValue(draft('d1', 'cancelled'));
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe('Copilot page', () => {
  it('opens the newest conversation and shows the tool behind each answer', async () => {
    render(<Copilot />);

    expect(await screen.findByText('Last close was 100.')).toBeInTheDocument();
    expect(listCopilotMessages).toHaveBeenCalledWith('c1');
    expect(screen.getByText(/via candles/)).toBeInTheDocument();
    expect(screen.getByText('BTC chat')).toBeInTheDocument();
  });

  it('sends a message and appends the streamed answer', async () => {
    const user = userEvent.setup();
    render(<Copilot />);
    await screen.findByText('Last close was 100.');

    await user.type(screen.getByLabelText('Message'), 'What is RSI?');
    await user.click(screen.getByRole('button', { name: 'Send' }));

    expect(sendCopilotMessageStream).toHaveBeenCalledWith(
      'c1',
      'What is RSI?',
      expect.any(Function),
    );
    expect(await screen.findByText('RSI is 42.')).toBeInTheDocument();
    expect(screen.getByText(/via indicator/)).toBeInTheDocument();
    // The sent turn is echoed in the thread even though the stream only
    // delivers the assistant message.
    expect(screen.getByText('What is RSI?')).toBeInTheDocument();
  });

  it('starts a conversation on the first message when none exists', async () => {
    listCopilotConversations.mockResolvedValue([]);
    listCopilotMessages.mockResolvedValue([]);
    const user = userEvent.setup();
    render(<Copilot />);
    await screen.findByText(/No conversations yet/);

    await user.type(screen.getByLabelText('Message'), 'Hello?');
    await user.click(screen.getByRole('button', { name: 'Send' }));

    expect(createCopilotConversation).toHaveBeenCalledWith('Hello?');
    expect(sendCopilotMessageStream).toHaveBeenCalledWith(
      'c2',
      'Hello?',
      expect.any(Function),
    );
  });

  it('reports a failed answer', async () => {
    sendCopilotMessageStream.mockRejectedValue(new Error('LLM request failed'));
    const user = userEvent.setup();
    render(<Copilot />);
    await screen.findByText('Last close was 100.');

    await user.type(screen.getByLabelText('Message'), 'Anything?');
    await user.click(screen.getByRole('button', { name: 'Send' }));

    expect(await screen.findByText('LLM request failed')).toBeInTheDocument();
  });

  it('reports an error frame from the stream', async () => {
    stream([{ type: 'error', detail: 'daily copilot token budget exhausted' }]);
    const user = userEvent.setup();
    render(<Copilot />);
    await screen.findByText('Last close was 100.');

    await user.type(screen.getByLabelText('Message'), 'Anything?');
    await user.click(screen.getByRole('button', { name: 'Send' }));

    expect(
      await screen.findByText('daily copilot token budget exhausted'),
    ).toBeInTheDocument();
  });

  it('confirms a pending draft from its card', async () => {
    listCopilotMessages.mockResolvedValue([
      message('m2', 'assistant', 'Draft ready.', {
        tool: 'draft_alert_rule',
        path: '',
        params: {},
        draft_id: 'd1',
      }),
    ]);
    listCopilotDrafts.mockResolvedValue([draft('d1')]);
    const user = userEvent.setup();
    render(<Copilot />);

    expect(await screen.findByText(/Create alert rule/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Confirm' }));

    expect(confirmCopilotDraft).toHaveBeenCalledWith('c1', 'd1');
    expect(await screen.findByText('Draft confirmed.')).toBeInTheDocument();
  });

  it('cancels a pending draft from its card', async () => {
    listCopilotMessages.mockResolvedValue([
      message('m2', 'assistant', 'Draft ready.', {
        tool: 'draft_alert_rule',
        path: '',
        params: {},
        draft_id: 'd1',
      }),
    ]);
    listCopilotDrafts.mockResolvedValue([draft('d1')]);
    const user = userEvent.setup();
    render(<Copilot />);

    await screen.findByText(/Create alert rule/);
    await user.click(screen.getByRole('button', { name: 'Cancel' }));

    expect(cancelCopilotDraft).toHaveBeenCalledWith('c1', 'd1');
    expect(await screen.findByText('Draft cancelled.')).toBeInTheDocument();
  });

  it('starts a fresh conversation from the New button', async () => {
    const user = userEvent.setup();
    render(<Copilot />);
    await screen.findByText('Last close was 100.');

    await user.click(screen.getByRole('button', { name: 'New' }));

    expect(createCopilotConversation).toHaveBeenCalledWith('New chat');
  });
});
