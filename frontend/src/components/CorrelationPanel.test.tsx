import { render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { client } from '../api/client';
import type { CorrelationSnapshot } from '../types';
import CorrelationPanel, { MATRIX_SYMBOLS } from './CorrelationPanel';

vi.mock('../api/client', () => ({
  client: {
    getCorrelation: vi.fn(async () => ({
      interval: '1h',
      from_ms: 0,
      to_ms: 0,
      benchmark: 'BTCUSDT',
      min_bars: 20,
      symbols: [],
      pairs: [],
      relative_strength: [],
      clusters: [],
    })),
  },
}));

const snapshot = (overrides: Partial<CorrelationSnapshot> = {}): CorrelationSnapshot => ({
  interval: '1h',
  from_ms: 0,
  to_ms: 1000,
  benchmark: 'BTCUSDT',
  min_bars: 20,
  symbols: ['AAA', 'BBB', 'BTCUSDT'],
  pairs: [
    { a: 'AAA', b: 'AAA', correlation: 1, overlap: 30 },
    { a: 'AAA', b: 'BBB', correlation: -0.5, overlap: 30 },
    { a: 'AAA', b: 'BTCUSDT', correlation: 0.25, overlap: 30 },
    { a: 'BBB', b: 'BBB', correlation: 1, overlap: 30 },
    { a: 'BBB', b: 'BTCUSDT', correlation: null, overlap: 3 },
    { a: 'BTCUSDT', b: 'BTCUSDT', correlation: 1, overlap: 30 },
  ],
  relative_strength: [
    { symbol: 'AAA', return_pct: 10, benchmark_return_pct: 4, excess_pct: 6 },
    { symbol: 'BBB', return_pct: -10, benchmark_return_pct: 4, excess_pct: -14 },
    { symbol: 'BTCUSDT', return_pct: 4, benchmark_return_pct: 4, excess_pct: 0 },
  ],
  clusters: [],
  ...overrides,
});

beforeEach(() => {
  vi.mocked(client.getCorrelation)
    .mockReset()
    .mockResolvedValue(snapshot());
});
afterEach(() => {
  vi.restoreAllMocks();
});

describe('CorrelationPanel', () => {
  it('requests the page interval and window', async () => {
    render(<CorrelationPanel interval="1h" days={7} />);

    expect(await screen.findByText(/benchmark BTCUSDT/)).toBeInTheDocument();
    expect(client.getCorrelation).toHaveBeenCalledWith('1h', 7);
  });

  it('renders a symmetric matrix with a unit diagonal', async () => {
    render(<CorrelationPanel interval="1h" days={7} />);

    await screen.findByText(/benchmark BTCUSDT/);
    // Three diagonal cells read 1.00; the -0.50 pair appears mirrored.
    expect(screen.getAllByText('1.00')).toHaveLength(3);
    expect(screen.getAllByText('-0.50')).toHaveLength(2);
    // A null pair renders as a dash, not as zero.
    expect(screen.getAllByText('—').length).toBeGreaterThan(0);
  });

  it('ranks relative strength by excess return', async () => {
    render(<CorrelationPanel interval="1h" days={7} />);

    await screen.findByText(/benchmark BTCUSDT/);
    expect(screen.getByText('+6.00%')).toBeInTheDocument();
    expect(screen.getByText('-14.00%')).toBeInTheDocument();
    expect(screen.getByText('+10.00%')).toBeInTheDocument();
    const rows = screen.getAllByRole('listitem');
    expect(rows[0]).toHaveTextContent('AAA');
  });

  it('caps the matrix columns it draws', async () => {
    const many = Array.from({ length: MATRIX_SYMBOLS + 2 }, (_, i) => `SYM${i}`);
    vi.mocked(client.getCorrelation).mockResolvedValue(
      snapshot({
        symbols: many,
        pairs: many.map((symbol) => ({
          a: symbol,
          b: symbol,
          correlation: 1,
          overlap: 30,
        })),
        relative_strength: many.map((symbol) => ({
          symbol,
          return_pct: 1,
          benchmark_return_pct: 1,
          excess_pct: 0,
        })),
      }),
    );
    render(<CorrelationPanel interval="1h" days={7} />);

    expect(
      await screen.findByText(`Showing ${MATRIX_SYMBOLS} of ${many.length} symbols.`),
    ).toBeInTheDocument();
  });

  it('shows an empty state when no symbol has candles', async () => {
    vi.mocked(client.getCorrelation).mockResolvedValue(snapshot({ symbols: [], pairs: [], relative_strength: [] }));
    render(<CorrelationPanel interval="1h" days={7} />);

    expect(
      await screen.findByText('No symbols with candles in this window.'),
    ).toBeInTheDocument();
  });

  it('renders co-movement clusters and hides singletons', async () => {
    vi.mocked(client.getCorrelation).mockResolvedValue(
      snapshot({ clusters: [['AAA', 'BBB'], ['BTCUSDT']] }),
    );
    render(<CorrelationPanel interval="1h" days={7} />);

    expect(await screen.findByLabelText('cluster AAA BBB')).toBeInTheDocument();
    expect(screen.queryByLabelText('cluster BTCUSDT')).not.toBeInTheDocument();
  });

  it('omits the cluster section when nothing moves together', async () => {
    vi.mocked(client.getCorrelation).mockResolvedValue(
      snapshot({ clusters: [['AAA'], ['BBB'], ['BTCUSDT']] }),
    );
    render(<CorrelationPanel interval="1h" days={7} />);

    await screen.findByText(/benchmark BTCUSDT/);
    expect(screen.queryByText('Co-movement clusters')).not.toBeInTheDocument();
  });

  it('reports a fetch failure', async () => {
    vi.mocked(client.getCorrelation).mockRejectedValue(new Error('gateway down'));
    render(<CorrelationPanel interval="1h" days={7} />);

    expect(await screen.findByText('gateway down')).toBeInTheDocument();
  });
});
