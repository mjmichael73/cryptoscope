package source

import (
	"context"
	"net/http"
	"testing"
	"time"

	"github.com/gorilla/websocket"

	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/domain"
)

func TestBinanceForceOrderEndpoint(t *testing.T) {
	got := binanceForceOrderEndpoint("wss://fstream.binance.com/ws/")
	want := "wss://fstream.binance.com/ws/!forceOrder@arr"
	if got != want {
		t.Fatalf("expected %q, got %q", want, got)
	}
}

func TestParseBinanceForceOrder(t *testing.T) {
	payload := []byte(`{"e":"forceOrder","E":1568014460893,"o":{"s":"BTCUSDT","S":"SELL","o":"LIMIT","f":"IOC","q":"0.014","p":"9910","ap":"9910","X":"FILLED","l":"0.014","z":"0.014","T":1568014460893}}`)

	liquidation, ok, err := parseBinanceForceOrder(payload)

	if err != nil || !ok {
		t.Fatalf("expected a parsed liquidation, got ok=%v err=%v", ok, err)
	}
	if liquidation.Symbol != "BTCUSDT" || liquidation.Source != "binance" {
		t.Fatalf("unexpected identity: %+v", liquidation)
	}
	// An exchange sell closes a long position.
	if liquidation.Side != "long" {
		t.Fatalf("expected a long liquidation, got %q", liquidation.Side)
	}
	if liquidation.Price != 9910 || liquidation.Size != 0.014 {
		t.Fatalf("unexpected price/size: %+v", liquidation)
	}
	if liquidation.TsMillis != 1568014460893 {
		t.Fatalf("unexpected time: %d", liquidation.TsMillis)
	}
	if !liquidation.Valid() {
		t.Fatal("parsed liquidation should be valid")
	}
}

func TestParseBinanceForceOrderMapsBuyToShort(t *testing.T) {
	payload := []byte(`{"e":"forceOrder","o":{"s":"ethusdt","S":"BUY","p":"2000","q":"2","T":10}}`)

	liquidation, ok, _ := parseBinanceForceOrder(payload)

	if !ok {
		t.Fatal("expected a parsed liquidation")
	}
	// An exchange buy closes a short position.
	if liquidation.Side != "short" {
		t.Fatalf("expected a short liquidation, got %q", liquidation.Side)
	}
	if liquidation.Symbol != "ETHUSDT" {
		t.Fatalf("expected the symbol upper-cased, got %q", liquidation.Symbol)
	}
}

func TestParseBinanceForceOrderSkipsBadFrames(t *testing.T) {
	cases := map[string]string{
		"another event": `{"e":"aggTrade","s":"BTCUSDT"}`,
		"no order":      `{"e":"forceOrder"}`,
		"bad price":     `{"e":"forceOrder","o":{"s":"BTCUSDT","S":"SELL","p":"x","q":"1","T":1}}`,
		"zero size":     `{"e":"forceOrder","o":{"s":"BTCUSDT","S":"SELL","p":"1","q":"0","T":1}}`,
	}
	for name, frame := range cases {
		t.Run(name, func(t *testing.T) {
			liquidation, ok, err := parseBinanceForceOrder([]byte(frame))
			if err != nil || ok {
				t.Fatalf("expected a skipped frame, got ok=%v err=%v", ok, err)
			}
			if liquidation.Valid() {
				t.Fatalf("skipped frame produced a valid liquidation: %+v", liquidation)
			}
		})
	}

	if _, _, err := parseBinanceForceOrder([]byte("not json")); err == nil {
		t.Fatal("expected a decode error for a non-JSON frame")
	}
}

func TestBinanceForceOrderStreamFiltersTrackedSymbols(t *testing.T) {
	_, url := newWSServer(t, func(conn *websocket.Conn, _ *http.Request) {
		frames := []string{
			`{"e":"forceOrder","o":{"s":"BTCUSDT","S":"SELL","p":"100","q":"1","T":1000}}`,
			`{"e":"forceOrder","o":{"s":"DOGEUSDT","S":"BUY","p":"1","q":"10","T":1001}}`,
		}
		for _, frame := range frames {
			_ = conn.WriteMessage(websocket.TextMessage, []byte(frame))
		}
		// Hold the connection open until the client cancels.
		_, _, _ = conn.ReadMessage()
	})
	stream := NewBinanceForceOrderStream(testStreamConfig(url))

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	received := make(chan domain.Liquidation, 2)
	done := make(chan error, 1)
	go func() {
		done <- stream.Run(ctx, []string{"BTCUSDT"}, func(l domain.Liquidation) {
			received <- l
		})
	}()

	select {
	case liquidation := <-received:
		if liquidation.Symbol != "BTCUSDT" || liquidation.Side != "long" {
			t.Fatalf("unexpected liquidation: %+v", liquidation)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("timed out waiting for a liquidation")
	}

	select {
	case extra := <-received:
		t.Fatalf("received an untracked symbol: %+v", extra)
	case <-time.After(100 * time.Millisecond):
	}

	cancel()
	select {
	case <-done:
	case <-time.After(2 * time.Second):
		t.Fatal("stream did not stop after cancellation")
	}
}
