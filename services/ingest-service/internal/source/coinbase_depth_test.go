package source

import (
	"context"
	"net/http"
	"strconv"
	"testing"
	"time"

	"github.com/gorilla/websocket"

	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/domain"
)

// depthFrameStream builds a stream with a controllable clock so the emit
// throttle is tested without sleeping.
func depthFrameStream(now *time.Time, interval time.Duration) *CoinbaseDepthStream {
	stream := NewCoinbaseDepthStream(StreamConfig{Logger: testStreamLogger()})
	stream.now = func() time.Time { return *now }
	stream.emitInterval = interval
	return stream
}

func TestCoinbaseDepthSnapshotAndUpdates(t *testing.T) {
	now := time.Unix(1000, 0)
	stream := depthFrameStream(&now, time.Second)
	books := make(map[string]*coinbaseDepthBook)

	snapshot, ok, err := stream.applyFrame(books, []byte(`{
		"type": "snapshot", "product_id": "BTC-USD",
		"bids": [["100", "1"], ["99", "2"]],
		"asks": [["101", "1"]]
	}`))
	if err != nil || !ok {
		t.Fatalf("expected the snapshot to be emitted, got ok=%v err=%v", ok, err)
	}
	if snapshot.Symbol != "BTCUSD" || snapshot.Source != "coinbase" || snapshot.TsMillis <= 0 {
		t.Fatalf("unexpected snapshot identity: %+v", snapshot)
	}
	if len(snapshot.Bids) != 2 || snapshot.Bids[0].Price != 100 || snapshot.Bids[1].Price != 99 {
		t.Fatalf("bids must be best-first: %+v", snapshot.Bids)
	}

	// A second frame inside the throttle window is folded into the book but
	// not republished.
	if _, ok, err := stream.applyFrame(books, []byte(`{
		"type": "l2update", "product_id": "BTC-USD",
		"changes": [["buy", "100", "0"], ["buy", "98", "3"], ["sell", "102", "4"]]
	}`)); err != nil || ok {
		t.Fatalf("expected the update to be throttled, got ok=%v err=%v", ok, err)
	}

	now = now.Add(2 * time.Second)
	updated, ok, err := stream.applyFrame(books, []byte(`{
		"type": "l2update", "product_id": "BTC-USD",
		"changes": [["sell", "101", "0"]]
	}`))
	if err != nil || !ok {
		t.Fatalf("expected the next update to be emitted, got ok=%v err=%v", ok, err)
	}
	if updated.Bids[0].Price != 99 {
		t.Fatalf("expected the removed bid to be gone, got %+v", updated.Bids)
	}
	if updated.Asks[0].Price != 102 {
		t.Fatalf("expected remaining asks to be sorted, got %+v", updated.Asks)
	}
}

func TestCoinbaseDepthUpdateBeforeSnapshotIgnored(t *testing.T) {
	now := time.Unix(1000, 0)
	stream := depthFrameStream(&now, 0)
	books := make(map[string]*coinbaseDepthBook)

	if _, ok, err := stream.applyFrame(books, []byte(`{
		"type": "l2update", "product_id": "BTC-USD",
		"changes": [["buy", "100", "1"]]
	}`)); err != nil || ok {
		t.Fatalf("an update without a book must be ignored, got ok=%v err=%v", ok, err)
	}
}

func TestCoinbaseDepthCapsLevels(t *testing.T) {
	now := time.Unix(1000, 0)
	stream := depthFrameStream(&now, 0)
	books := make(map[string]*coinbaseDepthBook)

	bids := "["
	for i := 0; i < coinbaseDepthLevels+5; i++ {
		if i > 0 {
			bids += ","
		}
		bids += `["` + strconv.Itoa(100-i) + `","1"]`
	}
	bids += "]"
	snapshot, ok, err := stream.applyFrame(books, []byte(
		`{"type":"snapshot","product_id":"BTC-USD","bids":`+bids+`,"asks":[["200","1"]]}`,
	))
	if err != nil || !ok {
		t.Fatalf("expected the snapshot to be emitted, got ok=%v err=%v", ok, err)
	}
	if len(snapshot.Bids) != coinbaseDepthLevels {
		t.Fatalf("expected %d bids, got %d", coinbaseDepthLevels, len(snapshot.Bids))
	}
	if snapshot.Bids[0].Price != 100 {
		t.Fatalf("expected the best bid first, got %+v", snapshot.Bids[0])
	}
}

func TestCoinbaseDepthErrorFrameEndsConnection(t *testing.T) {
	now := time.Unix(1000, 0)
	stream := depthFrameStream(&now, 0)
	_, _, err := stream.applyFrame(make(map[string]*coinbaseDepthBook), []byte(
		`{"type":"error","message":"rate limited"}`,
	))
	if err == nil || !isCoinbaseStreamError(err) {
		t.Fatalf("expected a provider error, got %v", err)
	}
}

func TestCoinbaseDepthStreamRun(t *testing.T) {
	frames := [][]byte{
		[]byte(`{"type":"snapshot","product_id":"BTC-USD","bids":[["100","1"]],"asks":[["101","1"]]}`),
		[]byte(`{"type":"l2update","product_id":"BTC-USD","changes":[["buy","100","2"]]}`),
	}
	_, wsURL := newWSServer(t, func(conn *websocket.Conn, _ *http.Request) {
		var subscribe map[string]any
		if err := conn.ReadJSON(&subscribe); err != nil {
			return
		}
		for _, frame := range frames {
			if err := conn.WriteMessage(websocket.TextMessage, frame); err != nil {
				return
			}
		}
		<-time.After(time.Second)
	})

	stream := NewCoinbaseDepthStream(testStreamConfig(wsURL))
	stream.emitInterval = 0 // publish every update in the test
	ctx, cancel := context.WithCancel(context.Background())
	got := make(chan domain.DepthSnapshot, 4)
	done := make(chan error, 1)
	go func() {
		done <- stream.Run(ctx, []string{"BTCUSDT"}, func(snapshot domain.DepthSnapshot) {
			got <- snapshot
		})
	}()

	for i := 0; i < len(frames); i++ {
		select {
		case snapshot := <-got:
			if snapshot.Symbol != "BTCUSD" {
				t.Fatalf("unexpected symbol %q", snapshot.Symbol)
			}
		case <-time.After(3 * time.Second):
			cancel()
			t.Fatal("timed out waiting for a depth snapshot")
		}
	}
	cancel()
	if err := <-done; err != context.Canceled {
		t.Fatalf("expected the cancelled context, got %v", err)
	}
}

func TestCoinbaseDepthStreamResyncsOnReconnect(t *testing.T) {
	connections := 0
	_, wsURL := newWSServer(t, func(conn *websocket.Conn, _ *http.Request) {
		connections++
		var subscribe map[string]any
		if err := conn.ReadJSON(&subscribe); err != nil {
			return
		}
		switch connections {
		case 1:
			// A stale update after the first snapshot must not survive the
			// reconnect: the second connection's book starts empty.
			_ = conn.WriteMessage(websocket.TextMessage, []byte(
				`{"type":"snapshot","product_id":"BTC-USD","bids":[["100","1"]],"asks":[["101","1"]]}`,
			))
		default:
			_ = conn.WriteMessage(websocket.TextMessage, []byte(
				`{"type":"l2update","product_id":"BTC-USD","changes":[["buy","90","9"]]}`,
			))
			_ = conn.WriteMessage(websocket.TextMessage, []byte(
				`{"type":"snapshot","product_id":"BTC-USD","bids":[["200","1"]],"asks":[["201","1"]]}`,
			))
		}
	})

	stream := NewCoinbaseDepthStream(testStreamConfig(wsURL))
	stream.emitInterval = 0
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	got := make(chan domain.DepthSnapshot, 8)
	go func() {
		_ = stream.Run(ctx, []string{"BTCUSDT"}, func(snapshot domain.DepthSnapshot) {
			got <- snapshot
		})
	}()

	first := waitDepth(t, got)
	if first.Bids[0].Price != 100 {
		t.Fatalf("unexpected first book: %+v", first.Bids)
	}
	second := waitDepth(t, got)
	if second.Bids[0].Price != 200 || len(second.Bids) != 1 {
		t.Fatalf("expected the reconnect snapshot to replace the book, got %+v", second.Bids)
	}
}

func waitDepth(t *testing.T, got <-chan domain.DepthSnapshot) domain.DepthSnapshot {
	t.Helper()
	select {
	case snapshot := <-got:
		return snapshot
	case <-time.After(3 * time.Second):
		t.Fatal("timed out waiting for a depth snapshot")
		return domain.DepthSnapshot{}
	}
}
