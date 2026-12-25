import type { Comparator, RuleCondition, RuleExpression } from "../types";

export const COMPARATORS: { value: Comparator; label: string }[] = [
  { value: "above", label: "Above" },
  { value: "below", label: "Below" },
  { value: "crosses_above", label: "Crosses above" },
  { value: "crosses_below", label: "Crosses below" },
  { value: "pct_change_above", label: "Rally ≥ %" },
  { value: "pct_change_below", label: "Drop ≥ %" },
  { value: "rsi_above", label: "RSI above" },
  { value: "rsi_below", label: "RSI below" },
  { value: "spread_above", label: "Spread ≥ (bps)" },
  { value: "spread_below", label: "Spread ≤ −(bps)" },
  { value: "spread_zscore_above", label: "Spread z-score ≥" },
  { value: "spread_percentile_above", label: "Spread percentile ≥ (0–100)" },
  { value: "spread_percentile_below", label: "Spread percentile ≤ (0–100)" },
  { value: "delta_divergence", label: "Delta divergence (gap ≥)" },
  { value: "absorption", label: "Absorption (volume ×)" },
  { value: "funding_above", label: "Funding above (rate)" },
  { value: "funding_below", label: "Funding below (rate)" },
  { value: "liquidation_above", label: "Liquidation net above (quote)" },
  { value: "liquidation_below", label: "Liquidation net below (quote)" },
  { value: "book_imbalance_above", label: "Book imbalance above (−1…1)" },
  { value: "book_imbalance_below", label: "Book imbalance below (−1…1)" },
  { value: "large_print_above", label: "Large-print net above (quote)" },
  { value: "large_print_below", label: "Large-print net below (quote)" },
  { value: "drawdown_pct_above", label: "Drawdown ≥ % (from peak)" },
  { value: "drawdown_pct_below", label: "Drawdown < % (from peak)" },
  { value: "volume_spike_above", label: "Volume spike ≥ (× avg)" },
  { value: "volume_spike_below", label: "Volume spike ≤ (× avg)" },
];

const MAX_DEPTH = 3;

function isSpread(comparator: Comparator): boolean {
  return comparator.startsWith("spread_");
}

function isPctChange(comparator: Comparator): boolean {
  return comparator.startsWith("pct_change");
}

// Percent-change, liquidation, large-print, drawdown, and volume-spike rules read a rolling time window.
function needsWindow(comparator: Comparator): boolean {
  return (
    isPctChange(comparator) ||
    comparator.startsWith("liquidation_") ||
    comparator.startsWith("large_print_") ||
    comparator.startsWith("drawdown_pct_") ||
    comparator.startsWith("volume_spike_")
  );
}

export function newCondition(symbols: string[]): RuleCondition {
  return {
    type: "condition",
    symbol: symbols[0] ?? "",
    comparator: "above",
    threshold: 0,
    window_seconds: 3600,
  };
}

export function newGroup(symbols: string[]): RuleExpression {
  return {
    type: "and",
    children: [newCondition(symbols), newCondition(symbols)],
  };
}

export function firstCondition(node: RuleExpression): RuleCondition | null {
  if (node.type === "condition") return node;
  if (node.type === "not") return firstCondition(node.child);
  for (const child of node.children) {
    const found = firstCondition(child);
    if (found) return found;
  }
  return null;
}

export function validateExpression(node: RuleExpression): string | null {
  if (node.type === "condition") {
    if (!node.symbol) return "Every condition needs a symbol";
    if (!Number.isFinite(node.threshold)) return "Every condition needs a threshold";
    if (isSpread(node.comparator) && !node.symbol_b) {
      return "Spread conditions need a quote symbol";
    }
    if (isSpread(node.comparator) && node.symbol_b === node.symbol) {
      return "A spread needs two different symbols";
    }
    return null;
  }
  if (node.type === "not") return validateExpression(node.child);
  if (node.children.length < 2) return "Every group needs at least two conditions";
  for (const child of node.children) {
    const error = validateExpression(child);
    if (error) return error;
  }
  return null;
}

export function countConditions(node: RuleExpression): number {
  if (node.type === "condition") return 1;
  if (node.type === "not") return countConditions(node.child);
  return node.children.reduce((total, child) => total + countConditions(child), 0);
}

function joinComparator(comparator: Comparator): string {
  return COMPARATORS.find((entry) => entry.value === comparator)?.label ?? comparator;
}

export function summarizeExpression(node: RuleExpression): string {
  if (node.type === "condition") {
    const second = node.symbol_b ? ` / ${node.symbol_b}` : "";
    const window = needsWindow(node.comparator) && node.window_seconds
      ? ` over ${node.window_seconds}s`
      : "";
    return `${node.symbol}${second} ${joinComparator(node.comparator)} ${node.threshold}${window}`;
  }
  if (node.type === "not") return `NOT (${summarizeExpression(node.child)})`;
  const joiner = node.type === "and" ? " AND " : " OR ";
  return `(${node.children.map(summarizeExpression).join(joiner)})`;
}

type Props = {
  value: RuleExpression;
  onChange: (next: RuleExpression) => void;
  symbols: string[];
};

export default function RuleExpressionBuilder({ value, onChange, symbols }: Props) {
  // The root is always a group so a rule can be composed without a wrapper.
  const root =
    value.type === "and" || value.type === "or"
      ? value
      : { type: "and" as const, children: [value] };

  return (
    <div className="space-y-3">
      <GroupEditor
        group={root}
        depth={1}
        symbols={symbols}
        onChange={onChange}
      />
      <p className="text-xs text-gray-500">
        All referenced symbols must tick on the rule interval. Conditions are
        evaluated on closed candles; a rule fires only when the whole expression
        is true.
      </p>
    </div>
  );
}

function GroupEditor({
  group,
  depth,
  symbols,
  onChange,
}: {
  group: { type: "and" | "or"; children: RuleExpression[] };
  depth: number;
  symbols: string[];
  onChange: (next: RuleExpression) => void;
}) {
  const updateChild = (index: number, child: RuleExpression) => {
    const children = group.children.map((candidate, i) => (i === index ? child : candidate));
    onChange({ ...group, children });
  };

  const removeChild = (index: number) => {
    onChange({ ...group, children: group.children.filter((_, i) => i !== index) });
  };

  const addCondition = () => {
    onChange({ ...group, children: [...group.children, newCondition(symbols)] });
  };

  const addGroup = () => {
    onChange({
      ...group,
      children: [
        ...group.children,
        {
          type: "and",
          children: [
            { ...newCondition(symbols), type: "condition" },
            { ...newCondition(symbols), type: "condition" },
          ],
        },
      ],
    });
  };

  return (
    <fieldset className="rounded-lg border border-gray-700 bg-gray-900/60 p-3 space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <legend className="sr-only">Expression group level {depth}</legend>
        <label className="text-xs text-gray-400" htmlFor={`group-connector-${depth}`}>
          Match
        </label>
        <select
          id={`group-connector-${depth}`}
          aria-label={`Group connector level ${depth}`}
          className="rounded border border-gray-700 bg-gray-800 px-2 py-1 text-sm"
          value={group.type}
          onChange={(event) =>
            onChange({ ...group, type: event.target.value as "and" | "or" })
          }
        >
          <option value="and">ALL conditions</option>
          <option value="or">ANY condition</option>
        </select>
        <span className="text-xs text-gray-500">
          {countConditions(group)} condition{countConditions(group) === 1 ? "" : "s"}
        </span>
      </div>

      <div className="space-y-3">
        {group.children.map((child, index) =>
          child.type === "condition" || child.type === "not" ? (
            <ConditionRow
              key={index}
              node={child}
              symbols={symbols}
              onChange={(next) => updateChild(index, next)}
              onRemove={() => removeChild(index)}
              canRemove={group.children.length > 2}
              depth={depth}
              index={index}
            />
          ) : (
            <div key={index} className="relative pl-3">
              <button
                type="button"
                aria-label={`Remove group at level ${depth} item ${index + 1}`}
                className="absolute right-0 top-0 z-10 rounded border border-rose-900 px-2 py-0.5 text-[10px] text-rose-300 hover:bg-rose-950/60"
                disabled={group.children.length <= 2}
                onClick={() => removeChild(index)}
              >
                Remove
              </button>
              <GroupEditor
                group={child}
                depth={depth + 1}
                symbols={symbols}
                onChange={(next) => updateChild(index, next)}
              />
            </div>
          ),
        )}
      </div>

      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          className="rounded border border-gray-700 px-3 py-1 text-xs text-gray-200 hover:bg-gray-800 disabled:opacity-40"
          disabled={group.children.length >= 6}
          onClick={addCondition}
        >
          + Condition
        </button>
        <button
          type="button"
          className="rounded border border-gray-700 px-3 py-1 text-xs text-gray-200 hover:bg-gray-800 disabled:opacity-40"
          disabled={group.children.length >= 6 || depth >= MAX_DEPTH}
          onClick={addGroup}
        >
          + Nested group
        </button>
      </div>
    </fieldset>
  );
}

function ConditionRow({
  node,
  symbols,
  onChange,
  onRemove,
  canRemove,
  depth,
  index,
}: {
  node: RuleExpression;
  symbols: string[];
  onChange: (next: RuleExpression) => void;
  onRemove: () => void;
  canRemove: boolean;
  depth: number;
  index: number;
}) {
  const negated = node.type === "not";
  const condition = negated ? node.child : node;
  if (condition.type !== "condition") {
    // A NOT around a nested group is rendered by the group editor instead.
    return null;
  }

  const emit = (next: RuleCondition) => {
    onChange(negated ? { type: "not", child: next } : next);
  };

  return (
    <div className="grid grid-cols-2 gap-2 rounded border border-gray-800 bg-gray-900 p-2 sm:grid-cols-12">
      <label className="text-xs text-gray-500 sm:col-span-2">
        Symbol
        <select
          aria-label={`Condition ${index + 1} level ${depth} symbol`}
          className="mt-1 w-full rounded border border-gray-700 bg-gray-800 px-2 py-1 text-sm text-gray-100"
          value={condition.symbol}
          onChange={(event) => emit({ ...condition, symbol: event.target.value })}
        >
          {symbols.map((symbol) => (
            <option key={symbol} value={symbol}>
              {symbol}
            </option>
          ))}
        </select>
      </label>

      <label className="text-xs text-gray-500 sm:col-span-3">
        Comparator
        <select
          aria-label={`Condition ${index + 1} level ${depth} comparator`}
          className="mt-1 w-full rounded border border-gray-700 bg-gray-800 px-2 py-1 text-sm text-gray-100"
          value={condition.comparator}
          onChange={(event) => {
            const comparator = event.target.value as Comparator;
            emit({
              ...condition,
              comparator,
              symbol_b: isSpread(comparator) ? condition.symbol_b ?? "" : null,
            });
          }}
        >
          {COMPARATORS.map((entry) => (
            <option key={entry.value} value={entry.value}>
              {entry.label}
            </option>
          ))}
        </select>
      </label>

      {isSpread(condition.comparator) && (
        <label className="text-xs text-gray-500 sm:col-span-2">
          Quote
          <select
            aria-label={`Condition ${index + 1} level ${depth} quote symbol`}
            className="mt-1 w-full rounded border border-gray-700 bg-gray-800 px-2 py-1 text-sm text-gray-100"
            value={condition.symbol_b ?? ""}
            onChange={(event) => emit({ ...condition, symbol_b: event.target.value })}
          >
            <option value="">Select…</option>
            {symbols
              .filter((symbol) => symbol !== condition.symbol)
              .map((symbol) => (
                <option key={symbol} value={symbol}>
                  {symbol}
                </option>
              ))}
          </select>
        </label>
      )}

      <label className="text-xs text-gray-500 sm:col-span-2">
        Threshold
        <input
          aria-label={`Condition ${index + 1} level ${depth} threshold`}
          className="mt-1 w-full rounded border border-gray-700 bg-gray-800 px-2 py-1 text-sm text-gray-100"
          type="number"
          step="any"
          value={condition.threshold}
          onChange={(event) => emit({ ...condition, threshold: Number(event.target.value) })}
        />
      </label>

      <label className="text-xs text-gray-500 sm:col-span-2">
        Window (s)
        <input
          aria-label={`Condition ${index + 1} level ${depth} window`}
          className="mt-1 w-full rounded border border-gray-700 bg-gray-800 px-2 py-1 text-sm text-gray-100 disabled:opacity-40"
          type="number"
          min={60}
          max={86400}
          disabled={!needsWindow(condition.comparator)}
          value={condition.window_seconds ?? 3600}
          onChange={(event) =>
            emit({ ...condition, window_seconds: Number(event.target.value) })
          }
        />
      </label>

      <label className="flex items-end gap-2 text-xs text-gray-300 sm:col-span-1">
        <input
          aria-label={`Negate condition ${index + 1} level ${depth}`}
          type="checkbox"
          checked={negated}
          onChange={(event) => {
            if (event.target.checked) {
              onChange({ type: "not", child: condition });
            } else {
              onChange(condition);
            }
          }}
        />
        NOT
      </label>

      <div className="flex items-end sm:col-span-12">
        <button
          type="button"
          aria-label={`Remove condition ${index + 1} level ${depth}`}
          className="rounded border border-rose-900 px-2 py-1 text-xs text-rose-300 hover:bg-rose-950/60 disabled:opacity-40"
          disabled={!canRemove}
          onClick={onRemove}
        >
          Remove
        </button>
      </div>
    </div>
  );
}
