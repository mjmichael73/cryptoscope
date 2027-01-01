import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import CommandPalette from "./CommandPalette";

const mocks = vi.hoisted(() => ({
  listSymbols: vi.fn(),
  listWatchlists: vi.fn(),
  listAlertRules: vi.fn(),
  listPortfolios: vi.fn(),
  listStrategies: vi.fn(),
}));

vi.mock("../api/client", () => ({ client: mocks }));
vi.mock("../auth/AuthContext", () => ({ useAuth: () => ({ isAdmin: false }) }));

function LocationProbe() {
  const location = useLocation();
  return <div data-testid="location">{`${location.pathname}${location.search}`}</div>;
}

function renderPalette(open = true) {
  const onClose = vi.fn();
  render(
    <MemoryRouter initialEntries={["/"]}>
      <CommandPalette open={open} onClose={onClose} />
      <Routes>
        <Route path="*" element={<LocationProbe />} />
      </Routes>
    </MemoryRouter>,
  );
  return { onClose };
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.listSymbols.mockResolvedValue({ symbols: ["BTCUSDT", "ETHUSDT"] });
  mocks.listWatchlists.mockResolvedValue([{ id: "w1", name: "Momentum" }]);
  mocks.listAlertRules.mockResolvedValue([
    { id: "r1", symbol: "BTCUSDT", status: "active" },
  ]);
  mocks.listPortfolios.mockResolvedValue([{ id: "p1", name: "Long term" }]);
  mocks.listStrategies.mockResolvedValue([{ id: "s1", name: "RSI reversal" }]);
});

describe("CommandPalette", () => {
  it("renders pages by default and closes on Escape", async () => {
    const user = userEvent.setup();
    const { onClose } = renderPalette();

    expect(screen.getByRole("dialog", { name: "Command palette" })).toBeInTheDocument();
    expect(screen.getByText("Dashboard")).toBeInTheDocument();
    expect(screen.getByText("Market Data")).toBeInTheDocument();

    await user.click(screen.getByLabelText("Search commands and symbols"));
    await user.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalledOnce();
  });

  it("searches symbols and navigates to the chart with the symbol", async () => {
    const user = userEvent.setup();
    const setSymbol = vi.fn();
    window.addEventListener("cryptoscope:set-symbol", setSymbol);
    renderPalette();

    await user.type(screen.getByLabelText("Search commands and symbols"), "eth");
    const option = await screen.findByText("ETHUSDT");
    await user.click(option);

    await waitFor(() =>
      expect(screen.getByTestId("location")).toHaveTextContent(
        "/market-data?symbol=ETHUSDT",
      ),
    );
    expect(setSymbol).toHaveBeenCalledOnce();
    expect((setSymbol.mock.calls[0][0] as CustomEvent<string>).detail).toBe("ETHUSDT");
    window.removeEventListener("cryptoscope:set-symbol", setSymbol);
  });

  it("navigates with the keyboard", async () => {
    const user = userEvent.setup();
    renderPalette();
    const input = screen.getByLabelText("Search commands and symbols");
    await user.click(input);
    await user.keyboard("{ArrowDown}");
    await user.keyboard("{Enter}");

    await waitFor(() =>
      expect(screen.getByTestId("location")).toHaveTextContent("/market-data"),
    );
  });

  it("finds tenant objects", async () => {
    const user = userEvent.setup();
    renderPalette();
    await user.type(screen.getByLabelText("Search commands and symbols"), "momentum");
    expect(await screen.findByText("Momentum")).toBeInTheDocument();
  });

  it("renders nothing when closed", () => {
    renderPalette(false);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});
