package source

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/gorilla/websocket"

	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/cursor"
)

// newWSServer upgrades every request and hands the connection to handler.
func newWSServer(t *testing.T, handler func(conn *websocket.Conn, r *http.Request)) (*httptest.Server, string) {
	t.Helper()
	upgrader := websocket.Upgrader{CheckOrigin: func(*http.Request) bool { return true }}
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		conn, err := upgrader.Upgrade(w, r, nil)
		if err != nil {
			return
		}
		defer conn.Close()
		handler(conn, r)
	}))
	t.Cleanup(server.Close)
	return server, "ws" + strings.TrimPrefix(server.URL, "http")
}

func testStreamConfig(url string) StreamConfig {
	return StreamConfig{
		URL:                url,
		Logger:             testStreamLogger(),
		BackoffBase:        time.Millisecond,
		BackoffMax:         5 * time.Millisecond,
		CursorSaveInterval: time.Millisecond,
	}
}

func TestParseBinanceStreamTrade(t *testing.T) {
	combined := []byte(`{"stream":"btcusdt@aggTrade","data":{"e":"aggTrade","s":"BTCUSDT","a":501,"p":"50000.5","q":"0.25","T":1700000000123,"m":false}}`)
	trade, ok, err := parseBinanceStreamTrade(combined)
	if err != nil || !ok {
		t.Fatalf("expected a parsed trade, got ok=%v err=%v", ok, err)
	}
	if trade.Symbol != "BTCUSDT" || trade.CursorKey != "BTCUSDT" || trade.Cursor != 501 {
		t.Fatalf("unexpected trade identity: %+v", trade)
	}
	if trade.Price != 50000.5 || trade.Size != 0.25 || !trade.Buy {
		t.Fatalf("unexpected trade values: %+v", trade)
	}
	if trade.Source != "binance" || trade.TsMillis != 1700000000123 {
		t.Fatalf("unexpected trade metadata: %+v", trade)
	}

	// A single raw stream sends the trade without the combined wrapper.
	raw := []byte(`{"e":"aggTrade","s":"ETHUSDT","a":9,"p":"3000","q":"1.5","T":1700000000000,"m":true}`)
	trade, ok, err = parseBinanceStreamTrade(raw)
	if err != nil || !ok {
		t.Fatalf("expected the raw payload to parse, got ok=%v err=%v", ok, err)
	}
	if trade.Symbol != "ETHUSDT" || trade.Buy {
		t.Fatalf("expected a taker-sell ETH trade, got %+v", trade)
	}
}

func TestParseBinanceStreamTradeSkipsNonTrades(t *testing.T) {
	cases := map[string]string{
		"other event":     `{"stream":"btcusdt@trade","data":{"e":"trade","s":"BTCUSDT","p":"1"}}`,
		"unparsable":      `{"stream":"btcusdt@aggTrade","data":{"e":"aggTrade","s":"BTCUSDT","p":"nope","q":"1","T":1}}`,
		"missing symbol":  `{"stream":"x","data":{"e":"aggTrade","p":"1","q":"1","T":1}}`,
		"negative volume": `{"stream":"btcusdt@aggTrade","data":{"e":"aggTrade","s":"BTCUSDT","p":"1","q":"-1","T":1}}`,
	}
	for name, payload := range cases {
		t.Run(name, func(t *testing.T) {
			if _, ok, err := parseBinanceStreamTrade([]byte(payload)); err != nil || ok {
				t.Fatalf("expected the frame to be skipped, got ok=%v err=%v", ok, err)
			}
		})
	}

	if _, _, err := parseBinanceStreamTrade([]byte(`not json`)); err == nil {
		t.Fatal("expected malformed JSON to be reported")
	}
}

func TestBinanceStreamEndpointBuildsCombinedStreams(t *testing.T) {
	endpoint := binanceStreamEndpoint("wss://stream.binance.com:9443/stream", []string{"BTCUSDT", "ethusdt"})
	want := "wss://stream.binance.com:9443/stream?streams=btcusdt%40aggTrade%2Fethusdt%40aggTrade"
	if endpoint != want {
		t.Fatalf("expected %q, got %q", want, endpoint)
	}
}

func TestBinanceTradeStreamSkipsTradesAtOrBelowTheCursor(t *testing.T) {
	_, url := newWSServer(t, func(conn *websocket.Conn, _ *http.Request) {
		_ = conn.WriteMessage(websocket.TextMessage, []byte(`{"stream":"btcusdt@aggTrade","data":{"e":"aggTrade","s":"BTCUSDT","a":200,"p":"50000","q":"1","T":1700000000000,"m":false}}`))
		_ = conn.WriteMessage(websocket.TextMessage, []byte(`{"stream":"btcusdt@aggTrade","data":{"e":"aggTrade","s":"BTCUSDT","a":201,"p":"50001","q":"0.5","T":1700000001000,"m":false}}`))
		<-time.After(500 * time.Millisecond)
	})

	store := cursor.NewMemoryStore()
	if err := store.Save(context.Background(), "binance", "BTCUSDT", 200); err != nil {
		t.Fatalf("seed cursor: %v", err)
	}

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	trades := make(chan Trade, 4)
	done := make(chan error, 1)
	stream := NewBinanceTradeStream(StreamConfig{
		URL:                url,
		CursorStore:        store,
		Logger:             testStreamLogger(),
		BackoffBase:        time.Millisecond,
		BackoffMax:         5 * time.Millisecond,
		CursorSaveInterval: time.Millisecond,
	})
	go func() { done <- stream.Run(ctx, []string{"BTCUSDT"}, func(trade Trade) { trades <- trade }) }()

	select {
	case trade := <-trades:
		if trade.Cursor != 201 {
			t.Fatalf("expected only the trade above the cursor, got %+v", trade)
		}
	case <-time.After(3 * time.Second):
		t.Fatal("timed out waiting for a trade")
	}
	select {
	case extra := <-trades:
		t.Fatalf("expected the replayed trade to be skipped, got %+v", extra)
	case <-time.After(150 * time.Millisecond):
	}

	cancel()
	select {
	case <-done:
	case <-time.After(3 * time.Second):
		t.Fatal("stream did not stop after cancellation")
	}

	value, ok, err := store.Load(context.Background(), "binance", "BTCUSDT")
	if err != nil || !ok || value != 201 {
		t.Fatalf("expected the cursor to advance to 201, got value=%d ok=%v err=%v", value, ok, err)
	}
}

func TestBinanceTradeStreamReconnectsAfterADisconnect(t *testing.T) {
	var connections atomic.Int32
	_, url := newWSServer(t, func(conn *websocket.Conn, _ *http.Request) {
		attempt := connections.Add(1)
		id := 10 + attempt
		payload, _ := json.Marshal(map[string]any{
			"stream": "btcusdt@aggTrade",
			"data": map[string]any{
				"e": "aggTrade", "s": "BTCUSDT", "a": id,
				"p": "50000", "q": "1", "T": 1700000000000, "m": false,
			},
		})
		_ = conn.WriteMessage(websocket.TextMessage, payload)
		// Returning closes the connection, forcing a reconnect.
	})
	// The server above closes every connection after one message, so each
	// connection must deliver exactly one trade.

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	trades := make(chan Trade, 4)
	stream := NewBinanceTradeStream(testStreamConfig(url))
	go func() { _ = stream.Run(ctx, []string{"BTCUSDT"}, func(trade Trade) { trades <- trade }) }()

	for i := 0; i < 2; i++ {
		select {
		case trade := <-trades:
			if trade.Symbol != "BTCUSDT" {
				t.Fatalf("unexpected trade %+v", trade)
			}
		case <-time.After(3 * time.Second):
			t.Fatalf("timed out waiting for trade %d", i+1)
		}
	}
	if connections.Load() < 2 {
		t.Fatalf("expected a reconnect, got %d connection(s)", connections.Load())
	}
}
