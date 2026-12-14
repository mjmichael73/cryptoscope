import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import Copilot from './Copilot';

const {
  listCopilotConversations,
  listCopilotMessages,
  createCopilotConversation,
  sendCopilotMessage,
} = vi.hoisted(() => ({
  listCopilotConversations: vi.fn(),
  listCopilotMessages: vi.fn(),
  createCopilotConversation: vi.fn(),
  sendCopilotMessage: vi.fn(),
}));

vi.mock('../api/client', () => ({
  client: {
    listCopilotConversations,
    listCopilotMessages,
    createCopilotConversation,
    sendCopilotMessage,
  },
}));

const conversation = { id: 'c1', title: 'BTC chat', created_at: '', updated_at: '' };

const message = (
  id: string,
  role: 'user' | 'assistant',
  content: string,
  tool: { tool: string; path: string; params: Record<string, string> } | null = null,
) => ({ id, role, content, tool, created_at: '2026-12-14T00:00:00Z' });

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
  createCopilotConversation.mockReset().mockResolvedValue({ id: 'c2' });
  sendCopilotMessage.mockReset().mockResolvedValue({
    message: message('m3', 'assistant', 'RSI is 42.', {
      tool: 'indicator',
      path: '/v1/indicators',
      params: { symbol: 'BTCUSDT' },
    }),
    tool: { tool: 'indicator', path: '/v1/indicators', params: { symbol: 'BTCUSDT' } },
  });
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

  it('sends a message and appends the answer', async () => {
    const user = userEvent.setup();
    render(<Copilot />);
    await screen.findByText('Last close was 100.');

    await user.type(screen.getByLabelText('Message'), 'What is RSI?');
    await user.click(screen.getByRole('button', { name: 'Send' }));

    expect(sendCopilotMessage).toHaveBeenCalledWith('c1', 'What is RSI?');
    expect(await screen.findByText('RSI is 42.')).toBeInTheDocument();
    expect(screen.getByText(/via indicator/)).toBeInTheDocument();
    // The sent turn is echoed in the thread even though the server only
    // returns the assistant message.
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
    expect(sendCopilotMessage).toHaveBeenCalledWith('c2', 'Hello?');
  });

  it('reports a failed answer', async () => {
    sendCopilotMessage.mockRejectedValue(new Error('LLM request failed'));
    const user = userEvent.setup();
    render(<Copilot />);
    await screen.findByText('Last close was 100.');

    await user.type(screen.getByLabelText('Message'), 'Anything?');
    await user.click(screen.getByRole('button', { name: 'Send' }));

    expect(await screen.findByText('LLM request failed')).toBeInTheDocument();
  });

  it('starts a fresh conversation from the New button', async () => {
    const user = userEvent.setup();
    render(<Copilot />);
    await screen.findByText('Last close was 100.');

    await user.click(screen.getByRole('button', { name: 'New' }));

    expect(createCopilotConversation).toHaveBeenCalledWith('New chat');
  });
});
