import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { SentimentReport } from "../types";
import SentimentCard, { sentimentColor } from "./SentimentCard";

function makeReport(overrides: Partial<SentimentReport> = {}): SentimentReport {
  return {
    interval: "1h",
    lookback_days: 7,
    from_ms: 1,
    to_ms: 2,
    available: true,
    score: 82.4,
    label: "Extreme greed",
    components: [
      { key: "momentum", label: "Momentum", score: 90, weight: 0.3, value: 8.1 },
      { key: "trend", label: "Trend", score: 80, weight: 0.2, value: 0.8 },
      { key: "breadth", label: "Breadth", score: 75, weight: 0.2, value: 0.75 },
      { key: "volatility", label: "Volatility", score: 70, weight: 0.15, value: 42 },
      { key: "buy_pressure", label: "Taker buy pressure", score: 88, weight: 0.15, value: 0.61 },
    ],
    history: [
      { ts_ms: 1, score: 60, label: "Greed" },
      { ts_ms: 2, score: 72, label: "Greed" },
      { ts_ms: 3, score: 82.4, label: "Extreme greed" },
    ],
    symbols_evaluated: 6,
    rows: [
      { symbol: "SOLUSDT", close: 150, return_pct: 15.2, volatility_pct: 55, buy_ratio: 0.66 },
      { symbol: "ETHUSDT", close: 3500, return_pct: 12.1, volatility_pct: 48, buy_ratio: 0.62 },
      { symbol: "BTCUSDT", close: 60000, return_pct: 10.0, volatility_pct: 40, buy_ratio: 0.6 },
      { symbol: "XRPUSDT", close: 0.6, return_pct: -2.0, volatility_pct: 60, buy_ratio: 0.48 },
      { symbol: "DOGEUSDT", close: 0.1, return_pct: -5.5, volatility_pct: 70, buy_ratio: 0.44 },
      { symbol: "ADAUSDT", close: 0.4, return_pct: -8.2, volatility_pct: 80, buy_ratio: 0.4 },
    ],
    ...overrides,
  };
}

describe("SentimentCard", () => {
  it("renders the score, label, components, and strongest/weakest symbols", () => {
    render(<SentimentCard report={makeReport()} />);

    expect(screen.getByRole("heading", { name: "Market sentiment" })).toBeInTheDocument();
    expect(screen.getByTestId("sentiment-score")).toHaveTextContent("82");
    expect(screen.getByTestId("sentiment-label")).toHaveTextContent("Extreme greed");
    expect(screen.getByText("Momentum")).toBeInTheDocument();
    expect(screen.getByText("Taker buy pressure")).toBeInTheDocument();
    expect(screen.getByLabelText(/Sentiment gauge at 82/)).toBeInTheDocument();

    // Strongest column.
    expect(screen.getByText("SOLUSDT")).toBeInTheDocument();
    expect(screen.getByText("+15.20%")).toBeInTheDocument();
    // Weakest column is reversed so the worst appears first.
    expect(screen.getByText("ADAUSDT")).toBeInTheDocument();
    expect(screen.getByText("-8.20%")).toBeInTheDocument();

    expect(screen.getByText(/6 symbols/)).toBeInTheDocument();
  });

  it("renders the insufficient-data state without a score", () => {
    render(
      <SentimentCard
        report={makeReport({
          available: false,
          score: null,
          label: "Insufficient data",
          components: [],
          history: [],
          rows: [],
          symbols_evaluated: 0,
        })}
      />,
    );
    expect(screen.getByText(/Not enough candle history/)).toBeInTheDocument();
  });

  it("maps scores to band colors", () => {
    expect(sentimentColor(10)).toBe("#f87171");
    expect(sentimentColor(35)).toBe("#fb923c");
    expect(sentimentColor(50)).toBe("#facc15");
    expect(sentimentColor(65)).toBe("#a3e635");
    expect(sentimentColor(90)).toBe("#34d399");
    expect(sentimentColor(null)).toBe("#6b7280");
  });
});
