package source

import (
	"context"
	"encoding/json"
	"fmt"
	"log/slog"
	"strings"
	"time"

	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/domain"
)

// LiquidationSink receives parsed forced orders from a long-lived stream.
type LiquidationSink func(domain.Liquidation)

// LiquidationStream is a long-lived forced-order subscription. Run reconnects
// with backoff until the context is cancelled and must never block on one
// connection.
type LiquidationStream interface {
	Name() string
	Run(ctx context.Context, symbols []string, sink LiquidationSink) error
}

// BinanceForceOrderStream subscribes to Binance USD-M futures' all-market
// forced-order feed (!forceOrder@arr).
//
// The feed carries every symbol at once, so Run filters frames against the
// tracked symbol set instead of subscribing per symbol. Futures symbols share
// the spot naming (BTCUSDT), which is what lets a liquidation line up with the
// spot candles the platform already stores.
type BinanceForceOrderStream struct {
	cfg StreamConfig
}

// NewBinanceForceOrderStream builds a forced-order stream. Zero config fields
// fall back to the defaults documented on StreamConfig.
func NewBinanceForceOrderStream(cfg StreamConfig) *BinanceForceOrderStream {
	return &BinanceForceOrderStream{cfg: cfg.withDefaults()}
}

// Name returns the provider name.
func (s *BinanceForceOrderStream) Name() string { return "binance" }

// Run subscribes to the all-market feed until ctx is cancelled.
func (s *BinanceForceOrderStream) Run(
	ctx context.Context, symbols []string, sink LiquidationSink,
) error {
	tracked := make(map[string]struct{}, len(symbols))
	for _, symbol := range symbols {
		tracked[strings.ToUpper(symbol)] = struct{}{}
	}
	return runReconnectLoop(
		ctx,
		s.cfg.Logger,
		"binance force-order stream disconnected, reconnecting",
		nil,
		s.cfg.BackoffBase,
		s.cfg.BackoffMax,
		func(ctx context.Context) error { return s.consume(ctx, tracked, sink) },
		func(context.Context) {},
	)
}

// consume handles one connection: dial, then read and parse forced orders.
func (s *BinanceForceOrderStream) consume(
	ctx context.Context, tracked map[string]struct{}, sink LiquidationSink,
) error {
	conn, stop, err := dialStream(ctx, s.cfg.Dialer, binanceForceOrderEndpoint(s.cfg.URL))
	if err != nil {
		return err
	}
	defer func() {
		stop()
		_ = conn.Close()
	}()

	for {
		_ = conn.SetReadDeadline(time.Now().Add(binanceReadIdleTimeout))
		_, payload, err := conn.ReadMessage()
		if err != nil {
			return fmt.Errorf("read binance force-order stream: %w", err)
		}
		liquidation, ok, parseErr := parseBinanceForceOrder(payload)
		if parseErr != nil {
			// One malformed frame must not drop the subscription.
			s.cfg.Logger.Warn("discarding malformed binance force-order payload",
				slog.String("error", parseErr.Error()),
			)
			continue
		}
		if !ok {
			continue
		}
		if _, wanted := tracked[liquidation.Symbol]; !wanted {
			continue
		}
		sink(liquidation)
	}
}

// binanceForceOrderEndpoint appends the all-market forced-order stream to the
// futures WebSocket base.
func binanceForceOrderEndpoint(base string) string {
	return strings.TrimRight(base, "/") + "/!forceOrder@arr"
}

// binanceForceOrderEnvelope is the feed's frame: an event name and one order.
type binanceForceOrderEnvelope struct {
	Event string             `json:"e"`
	Order *binanceForceOrder `json:"o"`
	// EventTime is Binance's numeric "E". It is modelled because Go's JSON
	// decoder falls back to case-insensitive matching: without this field "E"
	// is decoded into the string Event and the whole frame is rejected.
	EventTime int64 `json:"E"`
}

type binanceForceOrder struct {
	Symbol string `json:"s"`
	// Side is the exchange order side, SELL or BUY, not the position side.
	Side  string `json:"S"`
	Price string `json:"p"`
	Qty   string `json:"q"`
	Time  int64  `json:"T"`
}

// parseBinanceForceOrder maps one frame into a Liquidation. ok is false for a
// frame that carries no usable order; parseErr is reserved for a payload that
// is not JSON at all.
func parseBinanceForceOrder(payload []byte) (domain.Liquidation, bool, error) {
	var envelope binanceForceOrderEnvelope
	if err := json.Unmarshal(payload, &envelope); err != nil {
		return domain.Liquidation{}, false, fmt.Errorf("decode binance force-order payload: %w", err)
	}
	order := envelope.Order
	if envelope.Event != "forceOrder" || order == nil || order.Symbol == "" {
		return domain.Liquidation{}, false, nil
	}
	price, err := parseFloat(order.Price)
	if err != nil || price <= 0 {
		return domain.Liquidation{}, false, nil
	}
	size, err := parseFloat(order.Qty)
	if err != nil || size <= 0 {
		return domain.Liquidation{}, false, nil
	}
	ts := order.Time
	if ts <= 0 {
		ts = time.Now().UnixMilli()
	}
	// A liquidated long is closed by an exchange sell; a liquidated short by
	// an exchange buy.
	side := "short"
	if strings.EqualFold(order.Side, "SELL") {
		side = "long"
	}
	return domain.Liquidation{
		Symbol:   strings.ToUpper(order.Symbol),
		Source:   "binance",
		Side:     side,
		Price:    price,
		Size:     size,
		TsMillis: ts,
	}, true, nil
}
