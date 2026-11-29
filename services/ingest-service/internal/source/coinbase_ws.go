package source

import (
	"context"
	"encoding/json"
	"fmt"
	"log/slog"
	"strings"
	"time"
)

// coinbaseReadIdleTimeout bounds a silent connection. Coinbase sends a
// heartbeat every second, so a quiet socket is a dead one.
const coinbaseReadIdleTimeout = 90 * time.Second

// CoinbaseTradeStream subscribes to the `matches` channel of the public
// Coinbase Exchange WebSocket feed and folds each match into a trade.
//
// The subscription is per product (BTC-USD), while the tick is published under
// the quote it was priced in (BTCUSD), matching the REST source so USD and
// USDT quotes stay separate series. Reconnects resume from the persisted trade
// id per product.
type CoinbaseTradeStream struct {
	cfg StreamConfig
}

// NewCoinbaseTradeStream builds a Coinbase trade stream. Zero config fields fall
// back to the defaults documented on StreamConfig.
func NewCoinbaseTradeStream(cfg StreamConfig) *CoinbaseTradeStream {
	return &CoinbaseTradeStream{cfg: cfg.withDefaults()}
}

// Name returns the provider name.
func (s *CoinbaseTradeStream) Name() string { return "coinbase" }

// Run subscribes to the products behind symbols until ctx is cancelled.
func (s *CoinbaseTradeStream) Run(ctx context.Context, symbols []string, sink TradeSink) error {
	products := make([]string, 0, len(symbols))
	seen := make(map[string]struct{}, len(symbols))
	for _, symbol := range symbols {
		product := toProduct(symbol)
		if product == "" {
			s.cfg.Logger.Warn("skipping a symbol Coinbase cannot quote",
				slog.String("symbol", symbol),
			)
			continue
		}
		if _, ok := seen[product]; ok {
			continue
		}
		seen[product] = struct{}{}
		products = append(products, product)
	}
	if len(products) == 0 {
		return fmt.Errorf("coinbase trade stream: no configured symbol maps to a Coinbase product")
	}

	book := newCursorBook(s.cfg.CursorStore, s.Name(), s.cfg.CursorSaveInterval, s.cfg.Logger)
	// Cursor keys are product ids, because Coinbase trade ids are per product.
	book.restore(ctx, products)

	attempt := 0
	for {
		if ctx.Err() != nil {
			return ctx.Err()
		}
		err := s.consume(ctx, products, book, sink)
		book.save(ctx)
		if ctx.Err() != nil {
			return ctx.Err()
		}

		attempt++
		delay := reconnectDelay(attempt, s.cfg.BackoffBase, s.cfg.BackoffMax)
		s.cfg.Logger.Warn("coinbase trade stream disconnected, reconnecting",
			slog.Int("products", len(products)),
			slog.Int("attempt", attempt),
			slog.Duration("delay", delay),
			slog.String("error", err.Error()),
		)
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-time.After(delay):
		}
	}
}

// consume handles one connection: dial, subscribe, then read matches until the
// peer or the context closes it.
func (s *CoinbaseTradeStream) consume(
	ctx context.Context, products []string, book *cursorBook, sink TradeSink,
) error {
	conn, stop, err := dialStream(ctx, s.cfg.Dialer, s.cfg.URL)
	if err != nil {
		return err
	}
	defer func() {
		stop()
		_ = conn.Close()
	}()

	subscribe := map[string]any{
		"type":        "subscribe",
		"product_ids": products,
		"channels":    []string{"matches"},
	}
	if err := conn.WriteJSON(subscribe); err != nil {
		return fmt.Errorf("subscribe to coinbase matches: %w", err)
	}

	for {
		_ = conn.SetReadDeadline(time.Now().Add(coinbaseReadIdleTimeout))
		_, payload, err := conn.ReadMessage()
		if err != nil {
			return fmt.Errorf("read coinbase stream: %w", err)
		}
		trade, ok, parseErr := parseCoinbaseStreamTrade(payload)
		if parseErr != nil {
			// A provider error frame or malformed payload ends this
			// connection; the reconnect loop starts a fresh subscription.
			return parseErr
		}
		if !ok {
			continue
		}
		if !book.accept(trade.CursorKey, trade.Cursor) {
			continue
		}
		sink(trade)
		book.save(ctx)
	}
}

type coinbaseStreamMessage struct {
	Type      string `json:"type"`
	ProductID string `json:"product_id"`
	Price     string `json:"price"`
	Size      string `json:"size"`
	Side      string `json:"side"`
	Time      string `json:"time"`
	TradeID   int64  `json:"trade_id"`
	Message   string `json:"message"`
}

// parseCoinbaseStreamTrade maps one feed message into a Trade. ok is false for
// acknowledgements and heartbeats, which carry no trade.
func parseCoinbaseStreamTrade(payload []byte) (Trade, bool, error) {
	var msg coinbaseStreamMessage
	if err := json.Unmarshal(payload, &msg); err != nil {
		return Trade{}, false, fmt.Errorf("decode coinbase stream payload: %w", err)
	}
	switch msg.Type {
	case "match", "last_match":
	case "error":
		return Trade{}, false, fmt.Errorf("coinbase stream error: %s", msg.Message)
	default:
		// `subscriptions` acknowledgements and `heartbeat` frames.
		return Trade{}, false, nil
	}
	if msg.ProductID == "" {
		return Trade{}, false, nil
	}
	price, err := parseFloat(msg.Price)
	if err != nil || price <= 0 {
		return Trade{}, false, nil
	}
	size, err := parseFloat(msg.Size)
	if err != nil || size < 0 {
		return Trade{}, false, nil
	}
	ts := time.Now().UnixMilli()
	if parsed, timeErr := time.Parse(time.RFC3339Nano, msg.Time); timeErr == nil {
		ts = parsed.UnixMilli()
	}
	product := strings.ToUpper(msg.ProductID)
	return Trade{
		Symbol:    productSymbol(product),
		CursorKey: product,
		Source:    "coinbase",
		Cursor:    msg.TradeID,
		Price:     price,
		Size:      size,
		// The matches channel carries the maker order side, so the taker is
		// the buyer when the maker side is "sell".
		Buy:      strings.EqualFold(msg.Side, "sell"),
		TsMillis: ts,
	}, true, nil
}
