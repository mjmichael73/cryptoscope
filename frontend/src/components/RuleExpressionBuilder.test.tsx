import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import RuleExpressionBuilder, {
  countConditions,
  firstCondition,
  newCondition,
  newGroup,
  summarizeExpression,
  validateExpression,
} from './RuleExpressionBuilder';
import type { RuleCondition, RuleExpression } from '../types';

const SYMBOLS = ['BTCUSDT', 'ETHUSDT'];

const condition = (overrides: Partial<RuleCondition> = {}): RuleCondition => ({
  type: 'condition',
  symbol: 'BTCUSDT',
  comparator: 'above',
  threshold: 1,
  window_seconds: 3600,
  ...overrides,
});

function renderBuilder(value: RuleExpression, symbols = SYMBOLS) {
  const onChange = vi.fn();
  render(
    <RuleExpressionBuilder value={value} onChange={onChange} symbols={symbols} />,
  );
  return onChange;
}

describe('expression helpers', () => {
  it('builds a condition from the first symbol', () => {
    expect(newCondition(SYMBOLS)).toEqual({
      type: 'condition',
      symbol: 'BTCUSDT',
      comparator: 'above',
      threshold: 0,
      window_seconds: 3600,
    });
    expect(newCondition([]).symbol).toBe('');
  });

  it('builds a group with two conditions', () => {
    const group = newGroup(SYMBOLS);

    expect(group.type).toBe('and');
    expect(group.type !== 'condition' && group.type !== 'not' && group.children).toHaveLength(2);
  });

  it('finds the first condition through groups and negations', () => {
    expect(firstCondition(condition())).toEqual(condition());
    expect(firstCondition({ type: 'not', child: condition() })).toEqual(condition());
    expect(
      firstCondition({ type: 'and', children: [{ type: 'and', children: [condition()] }] }),
    ).toEqual(condition());
    expect(firstCondition({ type: 'and', children: [] })).toBeNull();
  });

  it('validates every condition shape', () => {
    expect(validateExpression(condition({ symbol: '' }))).toBe('Every condition needs a symbol');
    expect(validateExpression(condition({ threshold: Number.NaN }))).toBe(
      'Every condition needs a threshold',
    );
    expect(validateExpression(condition({ comparator: 'spread_above' }))).toBe(
      'Spread conditions need a quote symbol',
    );
    expect(
      validateExpression(condition({ comparator: 'spread_above', symbol_b: 'BTCUSDT' })),
    ).toBe('A spread needs two different symbols');
    expect(
      validateExpression(condition({ comparator: 'spread_above', symbol_b: 'ETHUSDT' })),
    ).toBeNull();
    expect(validateExpression({ type: 'not', child: condition({ symbol: '' }) })).toBe(
      'Every condition needs a symbol',
    );
    expect(validateExpression({ type: 'and', children: [condition()] })).toBe(
      'Every group needs at least two conditions',
    );
    expect(
      validateExpression({ type: 'or', children: [condition(), condition({ symbol: '' })] }),
    ).toBe('Every condition needs a symbol');
    expect(validateExpression({ type: 'or', children: [condition(), condition()] })).toBeNull();
  });

  it('counts conditions through every node type', () => {
    expect(countConditions(condition())).toBe(1);
    expect(countConditions({ type: 'not', child: condition() })).toBe(1);
    expect(
      countConditions({
        type: 'and',
        children: [condition(), { type: 'or', children: [condition(), condition()] }],
      }),
    ).toBe(3);
  });

  it('summarizes every node type', () => {
    expect(summarizeExpression(condition())).toBe('BTCUSDT Above 1');
    expect(summarizeExpression(condition({ symbol_b: 'ETHUSDT', comparator: 'spread_above' }))).toBe(
      'BTCUSDT / ETHUSDT Spread ≥ (bps) 1',
    );
    expect(summarizeExpression(condition({ comparator: 'pct_change_above', window_seconds: 60 }))).toBe(
      'BTCUSDT Rally ≥ % 1 over 60s',
    );
    expect(summarizeExpression({ type: 'not', child: condition() })).toBe('NOT (BTCUSDT Above 1)');
    expect(
      summarizeExpression({ type: 'and', children: [condition(), condition({ symbol: 'ETHUSDT' })] }),
    ).toBe('(BTCUSDT Above 1 AND ETHUSDT Above 1)');
    expect(
      summarizeExpression({ type: 'or', children: [condition(), condition({ symbol: 'ETHUSDT' })] }),
    ).toBe('(BTCUSDT Above 1 OR ETHUSDT Above 1)');
  });
});

describe('RuleExpressionBuilder', () => {
  it('appends a condition to the root group', () => {
    const onChange = renderBuilder(condition());

    fireEvent.click(screen.getByRole('button', { name: '+ Condition' }));

    expect(onChange).toHaveBeenCalledWith({
      type: 'and',
      children: [condition(), newCondition(SYMBOLS)],
    });
  });

  it('switches the group connector', () => {
    const onChange = renderBuilder({ type: 'and', children: [condition(), condition()] });

    fireEvent.change(screen.getByLabelText('Group connector level 1'), {
      target: { value: 'or' },
    });

    expect(onChange).toHaveBeenCalledWith({
      type: 'or',
      children: [condition(), condition()],
    });
  });

  it('allows removing a condition only when the group keeps two', () => {
    renderBuilder({ type: 'and', children: [condition(), condition()] });
    expect(screen.getByRole('button', { name: 'Remove condition 1 level 1' })).toBeDisabled();
  });

  it('removes a condition from a larger group', () => {
    const onChange = renderBuilder({
      type: 'and',
      children: [condition(), condition({ symbol: 'ETHUSDT' }), condition()],
    });

    fireEvent.click(screen.getByRole('button', { name: 'Remove condition 2 level 1' }));

    expect(onChange).toHaveBeenCalledWith({
      type: 'and',
      children: [condition(), condition()],
    });
  });

  it('adds a nested group', () => {
    const onChange = renderBuilder({ type: 'and', children: [condition(), condition()] });

    fireEvent.click(screen.getByRole('button', { name: '+ Nested group' }));

    const next = onChange.mock.calls[0][0] as RuleExpression;
    expect(next.type).toBe('and');
    if (next.type !== 'and') return;
    expect(next.children).toHaveLength(3);
    expect(next.children[2]).toEqual({
      type: 'and',
      children: [condition({ threshold: 0 }), condition({ threshold: 0 })],
    });
  });

  it('caps the group at six children', () => {
    renderBuilder({
      type: 'and',
      children: Array.from({ length: 6 }, () => condition()),
    });

    expect(screen.getByRole('button', { name: '+ Condition' })).toBeDisabled();
    expect(screen.getByRole('button', { name: '+ Nested group' })).toBeDisabled();
  });

  it('stops nesting at the maximum depth', () => {
    const deepest: RuleExpression = {
      type: 'and',
      children: [
        condition(),
        condition(),
        {
          type: 'and',
          children: [
            condition(),
            condition(),
            { type: 'and', children: [condition(), condition()] },
          ],
        },
      ],
    };
    renderBuilder(deepest);

    const nestedButtons = screen.getAllByRole('button', { name: '+ Nested group' });
    // Deeper groups render first in the DOM, so index 0 is the depth-3 one.
    expect(nestedButtons[0]).toBeDisabled();
  });

  it('emits a spread comparator with an empty quote', () => {
    const onChange = renderBuilder({ type: 'and', children: [condition(), condition()] });

    fireEvent.change(screen.getByLabelText('Condition 1 level 1 comparator'), {
      target: { value: 'spread_above' },
    });

    expect(onChange.mock.calls[0][0]).toEqual({
      type: 'and',
      children: [condition({ comparator: 'spread_above', symbol_b: '' }), condition()],
    });
  });

  it('shows the quote symbol picker for a spread condition', () => {
    const onChange = renderBuilder({
      type: 'and',
      children: [condition({ comparator: 'spread_above', symbol_b: '' }), condition()],
    });

    const quote = screen.getByLabelText('Condition 1 level 1 quote symbol');
    expect(
      Array.from(quote.querySelectorAll('option')).map((option) => option.textContent),
    ).toEqual(['Select…', 'ETHUSDT']);

    fireEvent.change(quote, { target: { value: 'ETHUSDT' } });
    expect(onChange.mock.calls[0][0]).toEqual({
      type: 'and',
      children: [
        condition({ comparator: 'spread_above', symbol_b: 'ETHUSDT' }),
        condition(),
      ],
    });
  });

  it('negates and un-negates a condition', () => {
    const onChange = renderBuilder({ type: 'and', children: [condition(), condition()] });

    fireEvent.click(screen.getByLabelText('Negate condition 1 level 1'));
    expect(onChange.mock.calls[0][0]).toEqual({
      type: 'and',
      children: [{ type: 'not', child: condition() }, condition()],
    });
  });

  it('renders a negated condition checked and unwraps it', () => {
    const onChange = renderBuilder({
      type: 'and',
      children: [{ type: 'not', child: condition() }, condition()],
    });

    const checkbox = screen.getByLabelText('Negate condition 1 level 1');
    expect(checkbox).toBeChecked();

    fireEvent.click(checkbox);
    expect(onChange.mock.calls[0][0]).toEqual({
      type: 'and',
      children: [condition(), condition()],
    });
  });

  it('edits the threshold and the percent-change window', () => {
    const onChange = renderBuilder({
      type: 'and',
      children: [condition({ comparator: 'pct_change_above' }), condition()],
    });

    fireEvent.change(screen.getByLabelText('Condition 1 level 1 threshold'), {
      target: { value: '12.5' },
    });
    expect(onChange.mock.calls[0][0]).toEqual({
      type: 'and',
      children: [condition({ comparator: 'pct_change_above', threshold: 12.5 }), condition()],
    });

    const window = screen.getByLabelText('Condition 1 level 1 window');
    expect(window).toBeEnabled();
    fireEvent.change(window, { target: { value: '600' } });
    expect(onChange.mock.calls[1][0]).toEqual({
      type: 'and',
      children: [condition({ comparator: 'pct_change_above', window_seconds: 600 }), condition()],
    });
  });

  it('disables the window for comparators that do not use it', () => {
    renderBuilder({ type: 'and', children: [condition(), condition()] });

    expect(screen.getByLabelText('Condition 1 level 1 window')).toBeDisabled();
  });
});
