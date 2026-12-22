import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import Replay from './Replay';

const {
  listSymbols,
  createStreamToken,
  listAlertRules,
  getReplayTriggers,
  createReplaySession,
  getReplaySession,
  placeReplayOrder,
  closeReplaySession,
} = vi.hoisted(() => ({
  listSymbols: vi.fn(),
  createStreamToken: vi.fn(),
  listAlertRules: vi.fn(),
  getReplayTriggers: vi.fn(),
  createReplaySession: vi.fn(),
  getReplaySession: vi.fn(),
  placeReplayOrder: vi.fn(),
  closeReplaySession: vi.fn(),
}));

vi.mock('../api/client', () => ({
  client: {
    listSymbols,
    createStreamToken,
    listAlertRules,
    getReplayTriggers,
    createReplaySession,
    getReplaySession,
    placeReplayOrder,
    closeReplaySession,
  },
}));

vi.mock('../components/CandleChart', () => ({
  default: ({
    candles,
    prints,
    markers,
  }: {
    candles: unknown[];
    prints?: unknown[];
    markers?: unknown[];
  }) => (
    <div
      data-testid="candle-chart"
      data-candles={String(candles.length)}
      data-prints={String(prints?.length ?? 0)}
      data-markers={String(markers?.length ?? 0)}
    />
  ),
}));

class FakeEventSource extends EventTarget {
  static instances: FakeEventSource[] = [];
  onerror: ((event: Event) => void) | null = null;
  closed = false;
  constructor(readonly url: string) {
    super();
    FakeEventSource.instances.push(this);
  }
  close() {
    this.closed = true;
  }
  emit(type: string, payload: unknown) {
    this.dispatchEvent(new MessageEvent(type, { data: JSON.stringify(payload) }));
  }
}

const sessionFixture = {
  id: 'session-1',
  tenant_id: 'tenant-1',
  symbol: 'BTCUSDT',
  interval: '1m',
  initial_equity: 10000,
  cash: 10000,
  realized_pnl: 0,
  status: 'active',
  last_price: 0,
  last_time_ms: 0,
  created_at: '2026-12-21T00:00:00Z',
  updated_at: '2026-12-21T00:00:00Z',
  equity: 10000,
  unrealized_pnl: 0,
  open_position: null,
  fills: [],
};

const openPosition = {
  id: 'pos-1',
  session_id: 'session-1',
  symbol: 'BTCUSDT',
  size: 1,
  entry_price: 2,
  entry_time_ms: 1000,
  exit_price: null,
  exit_time_ms: null,
  pnl: null,
  status: 'open',
};

const buyFill = {
  side: 'buy',
  price: 2,
  size: 1,
  notional: 2,
  reason: 'entry',
  fill_time_ms: 1000,
};

beforeEach(() => {
  FakeEventSource.instances = [];
  vi.stubGlobal('EventSource', FakeEventSource);
  listSymbols.mockReset().mockResolvedValue({ symbols: ['BTCUSDT', 'ETHUSDT'] });
  createStreamToken.mockReset().mockResolvedValue({ token: 'stream-token', expires_in: 60 });
  listAlertRules.mockReset().mockResolvedValue([
    { id: 'rule-1', symbol: 'BTCUSDT', comparator: 'above', threshold: 100 },
  ]);
  getReplayTriggers.mockReset().mockResolvedValue({
    rule_id: 'rule-1',
    symbol: 'BTCUSDT',
    interval: '1m',
    from_ms: 0,
    to_ms: 0,
    bars: 10,
    trigger_count: 1,
    triggers: [{ open_time_ms: 1000, close: 2, value: 1.5 }],
  });
  createReplaySession.mockReset().mockResolvedValue({ id: 'session-1' });
  getReplaySession.mockReset().mockResolvedValue(sessionFixture);
  placeReplayOrder.mockReset().mockResolvedValue(sessionFixture);
  closeReplaySession.mockReset().mockResolvedValue(sessionFixture);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const flush = async () => {
  await act(async () => {
    await Promise.resolve();
  });
};

describe('Replay page', () => {
  it('loads symbols and selects the first one', async () => {
    render(<Replay />);
    expect(await screen.findByLabelText('Symbol')).toHaveValue('BTCUSDT');
  });

  it('opens a paced replay stream and renders events as they arrive', async () => {
    const user = userEvent.setup();
    render(<Replay />);
    await screen.findByLabelText('Symbol');

    await user.click(screen.getByRole('button', { name: 'Start replay' }));
    await flush();

    expect(createStreamToken).toHaveBeenCalledWith(['BTCUSDT'], '1m');
    expect(FakeEventSource.instances).toHaveLength(1);
    const source = FakeEventSource.instances[0];
    const url = new URL(source.url, 'http://localhost');
    expect(url.pathname).toBe('/api/v1/replay');
    expect(url.searchParams.get('token')).toBe('stream-token');
    expect(url.searchParams.get('symbol')).toBe('BTCUSDT');
    expect(url.searchParams.get('interval')).toBe('1m');
    expect(url.searchParams.get('speed')).toBe('60');
    expect(Number(url.searchParams.get('to_ms'))).toBeGreaterThan(
      Number(url.searchParams.get('from_ms')),
    );

    await act(async () => {
      source.emit('replay_started', { events: 3 });
      source.emit('candle', {
        open_time_ms: 1000,
        open: 1,
        high: 2,
        low: 1,
        close: 2,
        volume: 5,
      });
      source.emit('print', { ts_ms: 1500, price: 2, size: 1, buy: true, notional: 2 });
    });

    expect(screen.getByTestId('candle-chart')).toHaveAttribute('data-candles', '1');
    expect(screen.getByTestId('candle-chart')).toHaveAttribute('data-prints', '1');
    expect(screen.getByText(/1 candles · 1 prints · 2\/3 events/)).toBeInTheDocument();

    await act(async () => {
      source.emit('replay_finished', { events: 3 });
    });
    expect(source.closed).toBe(true);
    expect(screen.getByRole('button', { name: 'Start replay' })).toBeEnabled();
  });

  it('stops the stream on demand', async () => {
    const user = userEvent.setup();
    render(<Replay />);
    await screen.findByLabelText('Symbol');

    await user.click(screen.getByRole('button', { name: 'Start replay' }));
    await flush();
    const source = FakeEventSource.instances[0];

    await user.click(screen.getByRole('button', { name: 'Stop' }));
    expect(source.closed).toBe(true);
  });

  it('reports a token failure', async () => {
    const user = userEvent.setup();
    createStreamToken.mockRejectedValue(new Error('auth expired'));
    render(<Replay />);
    await screen.findByLabelText('Symbol');

    await user.click(screen.getByRole('button', { name: 'Start replay' }));
    await flush();

    expect(await screen.findByText('auth expired')).toBeInTheDocument();
    expect(FakeEventSource.instances).toHaveLength(0);
  });

  it('marks triggers from the chosen rule as the replay reaches them', async () => {
    const user = userEvent.setup();
    render(<Replay />);
    await screen.findByLabelText('Symbol');

    await user.selectOptions(screen.getByLabelText('Alert rule'), 'rule-1');
    await user.click(screen.getByRole('button', { name: 'Start replay' }));
    await flush();

    expect(getReplayTriggers).toHaveBeenCalledWith(
      'rule-1',
      expect.any(Number),
      expect.any(Number),
    );
    const source = FakeEventSource.instances[0];
    const url = new URL(source.url, 'http://localhost');
    expect(url.searchParams.get('triggers')).toBe('1000');

    await act(async () => {
      source.emit('candle', {
        open_time_ms: 1000,
        open: 1,
        high: 2,
        low: 1,
        close: 2,
        volume: 5,
      });
      source.emit('trigger', { open_time_ms: 1000 });
    });

    expect(screen.getByTestId('candle-chart')).toHaveAttribute('data-markers', '1');
    expect(screen.getByText(/close 2\.00/)).toBeInTheDocument();
    expect(screen.getByText(/value 1\.50/)).toBeInTheDocument();
  });

  it('starts a practice account and buys at the replayed close', async () => {
    const user = userEvent.setup();
    placeReplayOrder.mockResolvedValue({
      ...sessionFixture,
      cash: 9998,
      equity: 10000,
      open_position: openPosition,
      fills: [buyFill],
    });
    render(<Replay />);
    await screen.findByLabelText('Symbol');

    await user.click(screen.getByRole('button', { name: 'Start replay' }));
    await flush();
    const source = FakeEventSource.instances[0];
    await act(async () => {
      source.emit('candle', {
        open_time_ms: 1000,
        open: 1,
        high: 2,
        low: 1,
        close: 2,
        volume: 5,
      });
    });

    await user.type(screen.getByLabelText('Replay fee bps'), '5');
    await user.click(screen.getByRole('button', { name: 'Start practice account' }));
    await flush();
    expect(createReplaySession).toHaveBeenCalledWith({
      symbol: 'BTCUSDT',
      interval: '1m',
      initial_equity: 10000,
      feeBps: 5,
      slippageBps: undefined,
    });
    expect(getReplaySession).toHaveBeenCalledWith('session-1');

    await user.click(screen.getByRole('button', { name: 'Buy' }));
    await flush();
    expect(placeReplayOrder).toHaveBeenCalledWith('session-1', {
      side: 'buy',
      price: 2,
      time_ms: 1000,
      size: 1,
    });
    expect(await screen.findByText(/Long 1 @ 2\.00/)).toBeInTheDocument();
  });

  it('sells the open position at the replayed close', async () => {
    const user = userEvent.setup();
    getReplaySession.mockResolvedValue({
      ...sessionFixture,
      cash: 9998,
      open_position: openPosition,
      fills: [buyFill],
    });
    placeReplayOrder.mockResolvedValue({
      ...sessionFixture,
      cash: 10002,
      realized_pnl: 2,
      fills: [
        buyFill,
        { ...buyFill, side: 'sell', reason: 'exit', fill_time_ms: 2000 },
      ],
    });
    render(<Replay />);
    await screen.findByLabelText('Symbol');

    await user.click(screen.getByRole('button', { name: 'Start replay' }));
    await flush();
    const source = FakeEventSource.instances[0];
    await act(async () => {
      source.emit('candle', {
        open_time_ms: 1000,
        open: 1,
        high: 2,
        low: 1,
        close: 2,
        volume: 5,
      });
    });
    await user.click(screen.getByRole('button', { name: 'Start practice account' }));
    await flush();

    await user.click(screen.getByRole('button', { name: 'Sell' }));
    await flush();
    expect(placeReplayOrder).toHaveBeenCalledWith('session-1', {
      side: 'sell',
      price: 2,
      time_ms: 1000,
    });
    expect(await screen.findByText('SELL')).toBeInTheDocument();
  });

  it('closes the practice account at the replayed close', async () => {
    const user = userEvent.setup();
    closeReplaySession.mockResolvedValue({ ...sessionFixture, status: 'closed' });
    render(<Replay />);
    await screen.findByLabelText('Symbol');

    await user.click(screen.getByRole('button', { name: 'Start replay' }));
    await flush();
    const source = FakeEventSource.instances[0];
    await act(async () => {
      source.emit('candle', {
        open_time_ms: 1000,
        open: 1,
        high: 2,
        low: 1,
        close: 2,
        volume: 5,
      });
    });
    await user.click(screen.getByRole('button', { name: 'Start practice account' }));
    await flush();

    await user.click(screen.getByRole('button', { name: 'Close account' }));
    await flush();
    expect(closeReplaySession).toHaveBeenCalledWith('session-1', {
      price: 2,
      time_ms: 1000,
    });
    expect(await screen.findByText(/BTCUSDT · 1m · closed/)).toBeInTheDocument();
  });

  it('keeps trading disabled until a candle arrives', async () => {
    const user = userEvent.setup();
    render(<Replay />);
    await screen.findByLabelText('Symbol');

    await user.click(screen.getByRole('button', { name: 'Start replay' }));
    await flush();
    await user.click(screen.getByRole('button', { name: 'Start practice account' }));
    await flush();

    expect(screen.getByRole('button', { name: 'Buy' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Sell' })).toBeDisabled();
  });
});
