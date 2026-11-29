package source

import (
	"context"
	"io"
	"log/slog"
	"net/http"
	"testing"
	"time"

	"github.com/gorilla/websocket"

	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/cursor"
)

func testStreamLogger() *slog.Logger {
	return slog.New(slog.NewTextHandler(io.Discard, nil))
}

func TestParseCoinbaseStreamTrade(t *testing.T) {
	match := []byte(`{"type":"match","product_id":"BTC-USD","price":"50000.5","size":"0.25","side":"buy","time":"2026-11-29T00:00:00.123Z","trade_id":42}`)
	trade, ok, err := parseCoinbaseStreamTrade(match)
	if err != nil || !ok {
		t.Fatalf("expected a parsed trade, got ok=%v err=%v", ok, err)
	}
	if trade.Symbol != "BTCUSD" {
		t.Fatalf("expected the USD quote symbol BTCUSD, got %q", trade.Symbol)
	}
	if trade.CursorKey != "BTC-USD" {
		t.Fatalf("expected the cursor key to be the product id, got %q", trade.CursorKey)
	}
	// A maker buy means the taker sold, so this match must not count as a
	// taker buy.
	if trade.Cursor != 42 || trade.Price != 50000.5 || trade.Size != 0.25 || trade.Buy {
		t.Fatalf("expected a taker sell from the maker-buy match, got %+v", trade)
	}
	if trade.Source != "coinbase" || trade.TsMillis == 0 {
		t.Fatalf("unexpected trade metadata: %+v", trade)
	}

	makerSell := []byte(`{"type":"match","product_id":"BTC-USD","price":"50000","size":"0.1","side":"sell","time":"2026-11-29T00:00:00Z","trade_id":43}`)
	takerBuy, ok, err := parseCoinbaseStreamTrade(makerSell)
	if err != nil || !ok || !takerBuy.Buy {
		t.Fatalf("expected a maker sell to be a taker buy, got ok=%v err=%v trade=%+v", ok, err, takerBuy)
	}

	// Acknowledgements and heartbeats carry no trade and are not errors.
	for _, payload := range []string{
		`{"type":"subscriptions","channels":[]}`,
		`{"type":"heartbeat","sequence":1}`,
	} {
		if _, ok, err := parseCoinbaseStreamTrade([]byte(payload)); err != nil || ok {
			t.Fatalf("expected %s to be skipped, got ok=%v err=%v", payload, ok, err)
		}
	}

	if _, _, err := parseCoinbaseStreamTrade([]byte(`{"type":"error","message":"failed to subscribe"}`)); err == nil {
		t.Fatal("expected a provider error frame to be reported")
	}
}

func TestCoinbaseTradeStreamSubscribesAndSkipsCountedTrades(t *testing.T) {
	subscribed := make(chan map[string]any, 1)
	_, url := newWSServer(t, func(conn *websocket.Conn, _ *http.Request) {
		var message map[string]any
		if err := conn.ReadJSON(&message); err != nil {
			return
		}
		subscribed <- message

		// Trade 11 was already counted by a previous run, so only 12 may be
		// delivered. Product ids, not internal symbols, key the cursor.
		_ = conn.WriteJSON(map[string]any{"type": "match", "product_id": "BTC-USD", "price": "50000", "size": "0.5", "side": "sell", "time": "2026-11-29T00:00:00Z", "trade_id": 11})
		_ = conn.WriteJSON(map[string]any{"type": "match", "product_id": "BTC-USD", "price": "50001", "size": "0.25", "side": "buy", "time": "2026-11-29T00:00:01Z", "trade_id": 12})
		<-time.After(500 * time.Millisecond)
	})

	store := cursor.NewMemoryStore()
	if err := store.Save(context.Background(), "coinbase", "BTC-USD", 11); err != nil {
		t.Fatalf("seed cursor: %v", err)
	}

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	trades := make(chan Trade, 4)
	done := make(chan error, 1)
	stream := NewCoinbaseTradeStream(StreamConfig{
		URL:                url,
		CursorStore:        store,
		Logger:             testStreamLogger(),
		BackoffBase:        time.Millisecond,
		BackoffMax:         5 * time.Millisecond,
		CursorSaveInterval: time.Millisecond,
	})
	go func() { done <- stream.Run(ctx, []string{"BTCUSDT"}, func(trade Trade) { trades <- trade }) }()

	select {
	case message := <-subscribed:
		if message["type"] != "subscribe" {
			t.Fatalf("expected a subscribe message, got %v", message)
		}
		c := message["channels"].([]any)
		if len(c) != 1 || c[0] != "matches" {
			t.Fatalf("expected the matches channel, got %v", c)
		}
		p := message["product_ids"].([]any)
		if len(p) != 1 || p[0] != "BTC-USD" {
			t.Fatalf("expected the BTC-USD product, got %v", p)
		}
	case <-time.After(3 * time.Second):
		t.Fatal("timed out waiting for the subscription")
	}

	select {
	case trade := <-trades:
		// Trade 12 has a maker buy, which is a taker sell.
		if trade.Cursor != 12 || trade.Symbol != "BTCUSD" || trade.Buy {
			t.Fatalf("expected the new BTCUSD taker sell, got %+v", trade)
		}
	case <-time.After(3 * time.Second):
		t.Fatal("timed out waiting for a trade")
	}
	select {
	case extra := <-trades:
		t.Fatalf("expected the counted trade to be skipped, got %+v", extra)
	case <-time.After(150 * time.Millisecond):
	}

	cancel()
	select {
	case <-done:
	case <-time.After(3 * time.Second):
		t.Fatal("stream did not stop after cancellation")
	}

	value, ok, err := store.Load(context.Background(), "coinbase", "BTC-USD")
	if err != nil || !ok || value != 12 {
		t.Fatalf("expected the product cursor to advance to 12, got value=%d ok=%v err=%v", value, ok, err)
	}
}

func TestCoinbaseTradeStreamRejectsSymbolsWithoutAProduct(t *testing.T) {
	stream := NewCoinbaseTradeStream(testStreamConfig("ws://127.0.0.1:1/unused"))
	err := stream.Run(context.Background(), []string{"NOTAPAIR"}, func(Trade) {})
	if err == nil {
		t.Fatal("expected an error when no symbol maps to a Coinbase product")
	}
}
