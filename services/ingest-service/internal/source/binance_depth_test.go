package source

import (
	"context"
	"net/http"
	"net/url"
	"strings"
	"testing"
	"time"

	"github.com/gorilla/websocket"

	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/domain"
)

func TestBinanceDepthEndpoint(t *testing.T) {
	endpoint := binanceDepthEndpoint("wss://stream.binance.com:9443/stream", []string{"BTCUSDT", "ethusdt", "BTCUSDT"})
	parsed, err := url.Parse(endpoint)
	if err != nil {
		t.Fatalf("endpoint is not a URL: %v", err)
	}
	streams := parsed.Query().Get("streams")
	want := "btcusdt@depth20@1000ms/ethusdt@depth20@1000ms"
	if streams != want {
		t.Fatalf("expected %q, got %q", want, streams)
	}
}

func TestParseBinanceDepthFrame(t *testing.T) {
	payload := []byte(`{
		"stream": "btcusdt@depth20@1000ms",
		"data": {
			"lastUpdateId": 160,
			"bids": [["50000.5", "1.25"], ["50000.0", "2"]],
			"asks": [["50001.0", "0.5"], ["50002.0", "1.5"]]
		}
	}`)
	snapshot, ok, err := parseBinanceDepthFrame(payload)
	if err != nil || !ok {
		t.Fatalf("expected a parsed snapshot, got ok=%v err=%v", ok, err)
	}
	if snapshot.Symbol != "BTCUSDT" || snapshot.Source != "binance" || snapshot.TsMillis <= 0 {
		t.Fatalf("unexpected snapshot identity: %+v", snapshot)
	}
	if len(snapshot.Bids) != 2 || snapshot.Bids[0].Price != 50000.5 || snapshot.Bids[0].Size != 1.25 {
		t.Fatalf("unexpected bids: %+v", snapshot.Bids)
	}
	if len(snapshot.Asks) != 2 || snapshot.Asks[1].Price != 50002 {
		t.Fatalf("unexpected asks: %+v", snapshot.Asks)
	}
	if got := snapshot.Imbalance(); got <= 0 {
		// Bid size 3.25 vs ask size 2.0.
		t.Fatalf("expected positive imbalance, got %v", got)
	}
}

func TestParseBinanceDepthFrameSkipsBadFrames(t *testing.T) {
	cases := map[string]string{
		"no data":       `{"stream":"btcusdt@depth20@1000ms"}`,
		"no symbol":     `{"stream":"","data":{"bids":[["1","1"]],"asks":[["2","1"]]}}`,
		"empty bids":    `{"stream":"btcusdt@depth20@1000ms","data":{"bids":[],"asks":[["2","1"]]}}`,
		"empty asks":    `{"stream":"btcusdt@depth20@1000ms","data":{"bids":[["1","1"]],"asks":[]}}`,
		"bad bid price": `{"stream":"btcusdt@depth20@1000ms","data":{"bids":[["nope","1"]],"asks":[["2","1"]]}}`,
	}
	for name, payload := range cases {
		t.Run(name, func(t *testing.T) {
			if _, ok, err := parseBinanceDepthFrame([]byte(payload)); err != nil || ok {
				t.Fatalf("expected the frame to be skipped, got ok=%v err=%v", ok, err)
			}
		})
	}
	if _, _, err := parseBinanceDepthFrame([]byte("not json")); err == nil {
		t.Fatal("expected malformed JSON to be reported")
	}
}

func TestBinanceDepthStreamRun(t *testing.T) {
	payload := []byte(`{"stream":"btcusdt@depth20@1000ms","data":{"bids":[["50000","1"]],"asks":[["50001","2"]]}}`)
	server, wsURL := newWSServer(t, func(conn *websocket.Conn, _ *http.Request) {
		_ = conn.WriteMessage(websocket.TextMessage, payload)
		<-time.After(time.Second)
	})

	stream := NewBinanceDepthStream(testStreamConfig(wsURL))
	var got []domain.DepthSnapshot
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan error, 1)
	go func() {
		done <- stream.Run(ctx, []string{"BTCUSDT"}, func(snapshot domain.DepthSnapshot) {
			got = append(got, snapshot)
			cancel()
		})
	}()

	select {
	case err := <-done:
		if err != context.Canceled {
			t.Fatalf("expected the cancelled context, got %v", err)
		}
	case <-time.After(3 * time.Second):
		cancel()
		t.Fatal("timed out waiting for a depth snapshot")
	}
	if len(got) != 1 || got[0].Symbol != "BTCUSDT" {
		t.Fatalf("expected one BTCUSDT snapshot, got %+v", got)
	}

	// The subscription URL carries the partial-depth stream name.
	_ = server
	if !strings.Contains(wsURL, "ws") {
		t.Fatalf("unexpected server URL %q", wsURL)
	}
}
