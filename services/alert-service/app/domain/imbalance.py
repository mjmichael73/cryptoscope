"""Pure evaluation for order-book imbalance alert rules.

The depth feed summarizes each stored snapshot as one imbalance number in
``[-1, 1]`` (positive means resting bids dominate). A rule compares the newest
value it has seen; the series is kept so a restart or a backtest can warm the
window from persisted rows.
"""

from __future__ import annotations

# One depth observation: (snapshot time in ms, imbalance in [-1, 1]).
ImbalancePoint = tuple[int, float]


def evaluate_imbalance(
    comparator: str, threshold: float, points: list[ImbalancePoint]
) -> tuple[bool, float]:
    """Evaluate one imbalance rule against the newest observation.

    Returns ``(triggered, current_value)``; without any observation the rule
    stays untriggered and reports 0. A non-imbalance comparator never fires on
    this path, mirroring ``evaluate_funding``.
    """
    if not points:
        return False, 0.0
    value = points[-1][1]
    if comparator == "book_imbalance_above":
        return value > threshold, value
    if comparator == "book_imbalance_below":
        return value < threshold, value
    return False, value
