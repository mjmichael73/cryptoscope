package source

import (
	"context"
	"encoding/json"
	"fmt"
	"log/slog"
	"sort"
	"strconv"
	"strings"
	"time"

	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/domain"
)

const (
	// coinbaseDepthLevels is the number of price levels per side emitted. It
	// matches the Binance partial-depth view so both venues fill the same
	// heatmap panel with the same record size.
	coinbaseDepthLevels = 20
	// defaultDepthEmitInterval throttles update emissions. Coinbase's level2
	// channel pushes one message per book change, often dozens per second;
	// republishing a full top-20 snapshot that often would flood the depth
	// topic. One second matches the tick aggregation grain and the Binance
	// partial-depth cadence.
	defaultDepthEmitInterval = time.Second
)

// CoinbaseDepthStream subscribes to the `level2` channel of the Coinbase
// Exchange WebSocket feed and folds its snapshot/update messages into top-N
// order-book snapshots per product.
//
// Unlike Binance's partial-depth stream, level2 sends one initial snapshot and
// then incremental updates, so the stream keeps a local book per product. The
// book is deliberately per connection: every reconnect starts with a fresh
// snapshot from the exchange, so there is no stale state to persist or restore.
// level2 carries no sequence number, so a gap cannot be detected in-band; the
// read deadline and reconnect loop are the recovery path, and the next
// connection's snapshot resyncs the book.
type CoinbaseDepthStream struct {
	cfg StreamConfig
	// emitInterval and now are fields so tests can drive the throttle
	// deterministically instead of sleeping.
	emitInterval time.Duration
	now          func() time.Time
}

// NewCoinbaseDepthStream builds a Coinbase depth stream. Zero config fields
// fall back to the defaults documented on StreamConfig.
func NewCoinbaseDepthStream(cfg StreamConfig) *CoinbaseDepthStream {
	return &CoinbaseDepthStream{
		cfg:          cfg.withDefaults(),
		emitInterval: defaultDepthEmitInterval,
		now:          time.Now,
	}
}

// Name returns the provider name.
func (s *CoinbaseDepthStream) Name() string { return "coinbase" }

// Run subscribes to the level2 channel for the products behind symbols until
// ctx is cancelled.
func (s *CoinbaseDepthStream) Run(ctx context.Context, symbols []string, sink DepthSink) error {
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
		return fmt.Errorf("coinbase depth stream: no configured symbol maps to a Coinbase product")
	}

	return runReconnectLoop(
		ctx,
		s.cfg.Logger,
		"coinbase depth stream disconnected, reconnecting",
		[]any{slog.Int("products", len(products))},
		s.cfg.BackoffBase,
		s.cfg.BackoffMax,
		func(ctx context.Context) error { return s.consume(ctx, products, sink) },
		func(context.Context) {},
	)
}

// consume handles one connection: dial, subscribe, then fold messages into the
// local books until the peer or the context closes it.
func (s *CoinbaseDepthStream) consume(ctx context.Context, products []string, sink DepthSink) error {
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
		"channels":    []string{"level2"},
	}
	if err := conn.WriteJSON(subscribe); err != nil {
		return fmt.Errorf("subscribe to coinbase level2: %w", err)
	}

	// A fresh map per connection: an update must never be applied to a book
	// from an earlier connection, whose snapshot may be arbitrarily stale.
	books := make(map[string]*coinbaseDepthBook, len(products))
	for {
		_ = conn.SetReadDeadline(time.Now().Add(coinbaseReadIdleTimeout))
		_, payload, err := conn.ReadMessage()
		if err != nil {
			return fmt.Errorf("read coinbase depth stream: %w", err)
		}
		snapshot, ok, parseErr := s.applyFrame(books, payload)
		if parseErr != nil {
			// Provider errors end this connection; malformed frames are
			// dropped so one bad message does not drop the subscription.
			if isCoinbaseStreamError(parseErr) {
				return parseErr
			}
			s.cfg.Logger.Warn("discarding malformed coinbase depth payload",
				slog.String("error", parseErr.Error()),
			)
			continue
		}
		if !ok {
			continue
		}
		sink(snapshot)
	}
}

// coinbaseDepthMessage is the level2 feed envelope. Snapshot frames carry the
// full book in bids/asks; l2update frames carry per-level changes as
// [side, price, size], where side is "buy" (bid) or "sell" (ask) and a size of
// zero removes the level.
type coinbaseDepthMessage struct {
	Type      string      `json:"type"`
	ProductID string      `json:"product_id"`
	Bids      [][2]string `json:"bids"`
	Asks      [][2]string `json:"asks"`
	Changes   [][3]string `json:"changes"`
	Time      string      `json:"time"`
	Message   string      `json:"message"`
}

// coinbaseStreamError marks a provider error frame so consume can end the
// connection instead of retrying the same subscription blindly.
type coinbaseStreamError struct{ message string }

func (e coinbaseStreamError) Error() string { return "coinbase stream error: " + e.message }

func isCoinbaseStreamError(err error) bool {
	_, ok := err.(coinbaseStreamError)
	return ok
}

// applyFrame folds one feed message into books and returns the snapshot to
// publish, if any. ok is false for acknowledgements, heartbeats, and updates
// that were throttled or arrived before their snapshot.
func (s *CoinbaseDepthStream) applyFrame(
	books map[string]*coinbaseDepthBook, payload []byte,
) (domain.DepthSnapshot, bool, error) {
	var msg coinbaseDepthMessage
	if err := json.Unmarshal(payload, &msg); err != nil {
		return domain.DepthSnapshot{}, false, fmt.Errorf("decode coinbase depth payload: %w", err)
	}

	switch msg.Type {
	case "error":
		return domain.DepthSnapshot{}, false, coinbaseStreamError{message: msg.Message}
	case "snapshot":
		book := newCoinbaseDepthBook()
		book.applyLevels(msg.Bids, msg.Asks)
		books[strings.ToUpper(msg.ProductID)] = book
		return s.emit(book, msg, true)
	case "l2update":
		book, ok := books[strings.ToUpper(msg.ProductID)]
		if !ok {
			// Updates before a snapshot cannot be applied to an unknown book;
			// the exchange always sends the snapshot first on a connection.
			return domain.DepthSnapshot{}, false, nil
		}
		book.applyChanges(msg.Changes)
		return s.emit(book, msg, false)
	default:
		// `subscriptions` acknowledgements and heartbeats carry no book.
		return domain.DepthSnapshot{}, false, nil
	}
}

// emit builds the top-N snapshot and applies the update throttle. A snapshot
// frame is always emitted: it is the resync point, so dropping it would delay
// the first usable book.
func (s *CoinbaseDepthStream) emit(
	book *coinbaseDepthBook, msg coinbaseDepthMessage, force bool,
) (domain.DepthSnapshot, bool, error) {
	now := s.now()
	if !force && now.Sub(book.lastEmit) < s.emitInterval {
		return domain.DepthSnapshot{}, false, nil
	}
	book.lastEmit = now

	ts := now.UnixMilli()
	if parsed, err := time.Parse(time.RFC3339Nano, msg.Time); err == nil {
		ts = parsed.UnixMilli()
	}
	bids, asks := book.levels(coinbaseDepthLevels)
	if len(bids) == 0 || len(asks) == 0 {
		// Half a book is useless for imbalance and heatmap reads.
		return domain.DepthSnapshot{}, false, nil
	}
	return domain.DepthSnapshot{
		Symbol:   productSymbol(strings.ToUpper(msg.ProductID)),
		Source:   "coinbase",
		TsMillis: ts,
		Bids:     bids,
		Asks:     asks,
	}, true, nil
}

// coinbaseDepthBook is one product's local book, keyed by the wire's decimal
// price strings so repeated levels collapse exactly instead of through float
// rounding.
type coinbaseDepthBook struct {
	bids     map[string]float64
	asks     map[string]float64
	lastEmit time.Time
}

func newCoinbaseDepthBook() *coinbaseDepthBook {
	return &coinbaseDepthBook{
		bids: make(map[string]float64),
		asks: make(map[string]float64),
	}
}

// applyLevels replaces both sides from a snapshot frame.
func (b *coinbaseDepthBook) applyLevels(bids, asks [][2]string) {
	b.bids = make(map[string]float64, len(bids))
	b.asks = make(map[string]float64, len(asks))
	for _, level := range bids {
		b.set(b.bids, level[0], level[1])
	}
	for _, level := range asks {
		b.set(b.asks, level[0], level[1])
	}
}

// applyChanges applies one l2update batch.
func (b *coinbaseDepthBook) applyChanges(changes [][3]string) {
	for _, change := range changes {
		side, price, size := change[0], change[1], change[2]
		switch strings.ToLower(side) {
		case "buy", "bid":
			b.set(b.bids, price, size)
		case "sell", "ask":
			b.set(b.asks, price, size)
		}
	}
}

// set stores one level, removing it when the new size is zero or invalid.
func (b *coinbaseDepthBook) set(side map[string]float64, price, size string) {
	parsedPrice, err := parseFloat(price)
	if err != nil || parsedPrice <= 0 {
		return
	}
	parsedSize, err := parseFloat(size)
	if err != nil || parsedSize <= 0 {
		delete(side, price)
		return
	}
	side[price] = parsedSize
}

// levels returns the best limit levels per side: bids by descending price,
// asks by ascending price.
func (b *coinbaseDepthBook) levels(limit int) ([]domain.DepthLevel, []domain.DepthLevel) {
	toLevels := func(side map[string]float64, descending bool) []domain.DepthLevel {
		levels := make([]domain.DepthLevel, 0, len(side))
		for rawPrice, size := range side {
			price, err := strconv.ParseFloat(rawPrice, 64)
			if err != nil || price <= 0 {
				continue
			}
			levels = append(levels, domain.DepthLevel{Price: price, Size: size})
		}
		sort.Slice(levels, func(i, j int) bool {
			if descending {
				return levels[i].Price > levels[j].Price
			}
			return levels[i].Price < levels[j].Price
		})
		if limit > 0 && len(levels) > limit {
			levels = levels[:limit]
		}
		return levels
	}
	return toLevels(b.bids, true), toLevels(b.asks, false)
}
