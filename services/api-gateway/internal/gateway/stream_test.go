package gateway

import (
	"context"
	"encoding/json"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"sync"
	"testing"
	"time"

	cryptov1 "github.com/mojimich2015/cryptoscope/proto/cryptoscope/v1"
	"github.com/mojimich2015/cryptoscope/services/api-gateway/internal/config"
)

func TestStreamHubBroadcastIsScopedToSeries(t *testing.T) {
	hub := newTestStreamHub()
	btc := streamSeries{TenantID: "tenant-a", Symbol: "BTCUSDT", Interval: "1m"}
	eth := streamSeries{TenantID: "tenant-a", Symbol: "ETHUSDT", Interval: "1m"}
	otherTenant := streamSeries{TenantID: "tenant-b", Symbol: "BTCUSDT", Interval: "1m"}

	a1 := newTestClient(btc)
	a2 := newTestClient(btc)
	b := newTestClient(otherTenant)
	c := newTestClient(eth)
	hub.addClient(a1)
	hub.addClient(a2)
	hub.addClient(b)
	hub.addClient(c)

	hub.broadcast(btc, "candle", map[string]any{"close": 100.0})

	for name, client := range map[string]*streamClient{"a1": a1, "a2": a2} {
		select {
		case msg := <-client.ch:
			assertContainsEvent(t, msg, "candle")
			if !strings.Contains(string(msg), "100") {
				t.Fatalf("%s received unexpected payload: %s", name, msg)
			}
		case <-time.After(time.Second):
			t.Fatalf("%s did not receive its series broadcast", name)
		}
	}
	for name, client := range map[string]*streamClient{"other tenant": b, "other symbol": c} {
		select {
		case msg := <-client.ch:
			t.Fatalf("%s received another series' broadcast: %s", name, msg)
		default:
		}
	}

	hub.Stop()
}

func TestStreamHubBroadcastDropsForSlowClients(t *testing.T) {
	hub := newTestStreamHub()
	series := streamSeries{TenantID: "tenant-a", Symbol: "BTCUSDT", Interval: "1m"}

	// Client with a full buffer.
	c := &streamClient{ch: make(chan []byte, 1), cancel: make(chan struct{}), series: []streamSeries{series}}
	hub.addClient(c)

	hub.broadcast(series, "candle", map[string]any{"close": 1.0})
	// This should not block (drop).
	hub.broadcast(series, "candle", map[string]any{"close": 2.0})

	select {
	case <-c.ch:
		// first message received
	default:
		t.Fatal("expected first message in buffer")
	}

	hub.Stop()
}

func TestStreamHubRemoveClient(t *testing.T) {
	hub := newTestStreamHub()
	series := streamSeries{TenantID: "tenant-a", Symbol: "BTCUSDT", Interval: "1m"}

	c := newTestClient(series)
	hub.addClient(c)
	hub.removeClient(c)

	if len(hub.cursors) != 0 {
		t.Fatalf("expected the series cursor to be removed, got %v", hub.cursors)
	}

	hub.broadcast(series, "candle", map[string]any{"close": 1.0})

	select {
	case <-c.ch:
		t.Fatal("removed client should not receive broadcast")
	case <-time.After(100 * time.Millisecond):
		// expected
	}

	hub.Stop()
}

func TestStreamHubRemoveNonexistentClient(t *testing.T) {
	hub := newTestStreamHub()

	c := newTestClient(streamSeries{TenantID: "tenant-a", Symbol: "BTCUSDT", Interval: "1m"})
	// Should not panic.
	hub.removeClient(c)

	hub.Stop()
}

func TestStreamHubConcurrentBroadcast(t *testing.T) {
	hub := newTestStreamHub()
	series := streamSeries{TenantID: "tenant-a", Symbol: "BTCUSDT", Interval: "1m"}

	clients := make([]*streamClient, 10)
	for i := range clients {
		clients[i] = newTestClient(series)
		hub.addClient(clients[i])
	}

	for i := 0; i < 20; i++ {
		go hub.broadcast(series, "candle", map[string]any{"i": i})
	}

	time.Sleep(100 * time.Millisecond)
	hub.Stop()
}

func TestStreamHubFetchAllIsolatesTenantsAndPollsEachSeriesOnce(t *testing.T) {
	fake := &fakeQueryService{candles: map[string][]*cryptov1.Candle{
		"tenant-a": {testCandle(100)},
		"tenant-b": {testCandle(200)},
	}}
	logger := testLogger()
	hub := newStreamHub(&Gateway{query: fake, logger: logger})
	defer hub.Stop()

	a1 := newTestClient(streamSeries{TenantID: "tenant-a", Symbol: "BTCUSDT", Interval: "1m"})
	a2 := newTestClient(streamSeries{TenantID: "tenant-a", Symbol: "BTCUSDT", Interval: "1m"})
	b := newTestClient(streamSeries{TenantID: "tenant-b", Symbol: "ETHUSDT", Interval: "5m"})
	hub.addClient(a1)
	hub.addClient(a2)
	hub.addClient(b)

	hub.fetchAll(streamChannelCandles)

	calls := fake.recordedCalls()
	if len(calls) != 2 {
		t.Fatalf("expected one query per distinct series, got %d: %+v", len(calls), calls)
	}
	want := map[string]bool{"tenant-a|BTCUSDT|1m": false, "tenant-b|ETHUSDT|5m": false}
	for _, call := range calls {
		key := call.tenant + "|" + call.symbol + "|" + call.interval
		if _, ok := want[key]; !ok {
			t.Fatalf("unexpected query for %s", key)
		}
		want[key] = true
	}
	for key, seen := range want {
		if !seen {
			t.Fatalf("missing query for %s", key)
		}
	}

	assertReceivedValue(t, a1, 100)
	assertReceivedValue(t, a2, 100)
	assertReceivedValue(t, b, 200)
}

func TestStreamHubFetchAllSkipsWithoutClients(t *testing.T) {
	fake := &fakeQueryService{}
	hub := newStreamHub(&Gateway{query: fake, logger: testLogger()})
	defer hub.Stop()

	hub.fetchAll(streamChannelCandles)

	if calls := fake.recordedCalls(); len(calls) != 0 {
		t.Fatalf("expected no queries without clients, got %+v", calls)
	}
}

func TestHandleSSETSHeaders(t *testing.T) {
	hub := newTestStreamHub()
	gw := &Gateway{streamHub: hub, logger: hub.logger}

	req := httptest.NewRequest(http.MethodGet, "/v1/candles/stream?symbol=BTCUSDT&interval=1m", nil)
	req.Header.Set("X-Tenant-Id", "tenant-a")
	rr := httptest.NewRecorder()

	ctx, cancel := context.WithCancel(req.Context())
	req = req.WithContext(ctx)

	done := make(chan struct{})
	go func() {
		defer close(done)
		gw.handleSSE(rr, req)
	}()

	// Wait for the initial connected event.
	time.Sleep(50 * time.Millisecond)
	cancel()
	<-done

	body := rr.Body.String()
	if !strings.Contains(body, "event: connected") {
		t.Fatalf("expected 'event: connected' in response, got: %s", body)
	}

	ct := rr.Header().Get("Content-Type")
	if ct != "text/event-stream" {
		t.Fatalf("expected text/event-stream, got %s", ct)
	}

	cache := rr.Header().Get("Cache-Control")
	if cache != "no-cache" {
		t.Fatalf("expected no-cache, got %s", cache)
	}

	hub.Stop()
}

func TestHandleSSEStreamsBroadcastData(t *testing.T) {
	hub := newTestStreamHub()
	gw := &Gateway{streamHub: hub, logger: hub.logger}
	series := streamSeries{TenantID: "tenant-a", Symbol: "BTCUSDT", Interval: "1m"}

	req := httptest.NewRequest(http.MethodGet, "/v1/candles/stream?symbol=BTCUSDT&interval=1m", nil)
	req.Header.Set("X-Tenant-Id", "tenant-a")
	rr := httptest.NewRecorder()

	ctx, cancel := context.WithCancel(req.Context())
	req = req.WithContext(ctx)

	done := make(chan struct{})
	go func() {
		defer close(done)
		gw.handleSSE(rr, req)
	}()

	waitForClients(t, hub, 1)

	hub.broadcast(series, "candle", map[string]any{"close": 9999.0})

	time.Sleep(100 * time.Millisecond)
	cancel()
	<-done

	body := rr.Body.String()
	if !strings.Contains(body, "event: connected") {
		t.Fatal("missing connected event")
	}
	if !strings.Contains(body, "9999") {
		t.Fatalf("expected candle data in response, got: %s", body)
	}

	hub.Stop()
}

func TestHandleSSERejectsMissingSymbol(t *testing.T) {
	hub := newTestStreamHub()
	gw := &Gateway{streamHub: hub, logger: hub.logger}

	req := httptest.NewRequest(http.MethodGet, "/v1/candles/stream", nil)
	req.Header.Set("X-Tenant-Id", "tenant-a")
	rr := httptest.NewRecorder()
	gw.handleSSE(rr, req)

	if rr.Code != http.StatusBadRequest {
		t.Fatalf("expected 400, got %d", rr.Code)
	}

	hub.Stop()
}

func TestHandleSSERejectsMissingTenant(t *testing.T) {
	hub := newTestStreamHub()
	gw := &Gateway{streamHub: hub, logger: hub.logger}

	req := httptest.NewRequest(http.MethodGet, "/v1/candles/stream?symbol=BTCUSDT&interval=1m", nil)
	rr := httptest.NewRecorder()
	gw.handleSSE(rr, req)

	if rr.Code != http.StatusUnauthorized {
		t.Fatalf("expected 401, got %d", rr.Code)
	}

	hub.Stop()
}

func TestHandleSSENoFlusherReturns500(t *testing.T) {
	hub := newTestStreamHub()
	gw := &Gateway{streamHub: hub, logger: hub.logger}

	req := httptest.NewRequest(http.MethodGet, "/v1/candles/stream?symbol=BTCUSDT&interval=1m", nil)
	req.Header.Set("X-Tenant-Id", "tenant-a")

	// Use a ResponseWriter that does NOT implement Flusher.
	w := &nonFlusherWriter{ResponseWriter: httptest.NewRecorder()}
	gw.handleSSE(w, req)

	if w.status != http.StatusInternalServerError {
		t.Fatalf("expected 500, got %d", w.status)
	}

	hub.Stop()
}

func TestStreamRoutesRequireAuthenticationOutsideDevMode(t *testing.T) {
	gw := New(nil, &config.Config{
		DevMode:           false,
		StreamTokenSecret: "test-stream-token-secret",
		CommandHTTP:       "http://localhost:18002",
		AlertHTTP:         "http://localhost:18003",
	}, testLogger(), nil, nil)
	defer gw.streamHub.Stop()

	cases := []struct{ method, path string }{
		{http.MethodPost, "/v1/candles/stream-token?symbol=BTCUSDT&interval=1m"},
		{http.MethodGet, "/v1/candles/stream?symbol=BTCUSDT&interval=1m"},
	}
	for _, tc := range cases {
		req := httptest.NewRequest(tc.method, tc.path, nil)
		rr := httptest.NewRecorder()
		gw.ServeHTTP(rr, req)
		if rr.Code != http.StatusUnauthorized {
			t.Fatalf("%s %s: expected 401 without credentials, got %d", tc.method, tc.path, rr.Code)
		}
	}
}

func TestStreamTokenRouteRejectsInvalidSeries(t *testing.T) {
	gw := New(nil, &config.Config{DevMode: true, StreamTokenSecret: "test-stream-token-secret"}, testLogger(), nil, nil)
	defer gw.streamHub.Stop()

	for _, path := range []string{
		"/v1/candles/stream-token",
		"/v1/candles/stream-token?symbol=BTC-USDT&interval=1m",
		"/v1/candles/stream-token?symbol=BTCUSDT&interval=15m",
	} {
		req := httptest.NewRequest(http.MethodPost, path, nil)
		req.Header.Set("X-Tenant-Id", "tenant-a")
		rr := httptest.NewRecorder()
		gw.ServeHTTP(rr, req)
		if rr.Code != http.StatusBadRequest {
			t.Fatalf("%s: expected 400, got %d", path, rr.Code)
		}
	}
}

func TestStreamRouteBindsTokenToTenantAndSeries(t *testing.T) {
	gw := New(nil, &config.Config{DevMode: true, StreamTokenSecret: "test-stream-token-secret"}, testLogger(), nil, nil)
	defer gw.streamHub.Stop()

	tokenA := mintStreamToken(t, gw, "tenant-a", "BTCUSDT", "1m")
	tokenB := mintStreamToken(t, gw, "tenant-b", "ETHUSDT", "5m")

	rrA, cancelA, doneA := connectStream(t, gw, "/v1/candles/stream?token="+url.QueryEscape(tokenA)+"&symbol=BTCUSDT&interval=1m")
	waitForClients(t, gw.streamHub, 1)
	rrB, cancelB, doneB := connectStream(t, gw, "/v1/candles/stream?token="+url.QueryEscape(tokenB)+"&symbol=ETHUSDT&interval=5m")
	waitForClients(t, gw.streamHub, 2)

	series := registeredSeries(gw.streamHub)
	want := map[streamSeries]bool{
		{TenantID: "tenant-a", Symbol: "BTCUSDT", Interval: "1m"}: true,
		{TenantID: "tenant-b", Symbol: "ETHUSDT", Interval: "5m"}: true,
	}
	if len(series) != len(want) {
		t.Fatalf("expected %d subscriptions, got %+v", len(want), series)
	}
	for _, s := range series {
		if !want[s] {
			t.Fatalf("unexpected subscription %+v", s)
		}
	}

	cancelA()
	cancelB()
	<-doneA
	<-doneB

	if !strings.Contains(rrA.Body.String(), "event: connected") || !strings.Contains(rrB.Body.String(), "event: connected") {
		t.Fatal("expected both token-authenticated streams to connect")
	}
}

func TestStreamRouteRejectsTokenForAnotherSeries(t *testing.T) {
	gw := New(nil, &config.Config{DevMode: true, StreamTokenSecret: "test-stream-token-secret"}, testLogger(), nil, nil)
	defer gw.streamHub.Stop()

	token := mintStreamToken(t, gw, "tenant-a", "BTCUSDT", "1m")
	for _, path := range []string{
		"/v1/candles/stream?token=" + url.QueryEscape(token) + "&symbol=ETHUSDT&interval=1m",
		"/v1/candles/stream?token=" + url.QueryEscape(token) + "&symbol=BTCUSDT&interval=5m",
	} {
		assertRejectedStream(t, gw, path)
	}
}

func TestStreamRouteRejectsExpiredToken(t *testing.T) {
	gw := New(nil, &config.Config{DevMode: true, StreamTokenSecret: "test-stream-token-secret"}, testLogger(), nil, nil)
	defer gw.streamHub.Stop()

	token := mintStreamToken(t, gw, "tenant-a", "BTCUSDT", "1m")
	gw.streamTokens.now = func() time.Time { return time.Now().Add(2 * time.Minute) }

	assertRejectedStream(t, gw, "/v1/candles/stream?token="+url.QueryEscape(token)+"&symbol=BTCUSDT&interval=1m")
}

func TestStreamHubRefetchesTheLastClosedBar(t *testing.T) {
	fake := &fakeQueryService{}
	hub := newStreamHub(&Gateway{query: fake, logger: testLogger()})
	defer hub.Stop()

	series := streamSeries{TenantID: "tenant-a", Symbol: "BTCUSDT", Interval: "1h"}
	hub.addClient(newTestClient(series))
	hub.fetchSeries(series)

	calls := fake.recordedCalls()
	if len(calls) != 1 {
		t.Fatalf("expected one query, got %+v", calls)
	}
	// Closed bars land in the store up to one interval after the latest poll
	// cursor, so the read must reach two intervals back or the bar is missed.
	if calls[0].from > time.Now().Add(-2*time.Hour).UnixMilli() {
		t.Fatalf("expected the read to start two intervals back, got %d", calls[0].from)
	}
	if calls[0].to < time.Now().Add(-time.Minute).UnixMilli() {
		t.Fatalf("expected the read to end at the poll time, got %d", calls[0].to)
	}
}

func TestStreamHubDeliversAClosedBarOnce(t *testing.T) {
	closed := testCandle(100)
	fake := &fakeQueryService{candles: map[string][]*cryptov1.Candle{
		"tenant-a": {closed},
	}}
	hub := newStreamHub(&Gateway{query: fake, logger: testLogger()})
	defer hub.Stop()

	series := streamSeries{TenantID: "tenant-a", Symbol: "BTCUSDT", Interval: "1m"}
	client := newTestClient(series)
	hub.addClient(client)

	hub.fetchSeries(series)
	select {
	case msg := <-client.ch:
		assertContainsEvent(t, msg, "candle")
	case <-time.After(time.Second):
		t.Fatal("client did not receive the closed candle")
	}

	// The next poll re-reads the same bar; it must not be broadcast twice.
	hub.fetchSeries(series)
	select {
	case msg := <-client.ch:
		t.Fatalf("the same bar was delivered twice: %s", msg)
	case <-time.After(100 * time.Millisecond):
	}
}

func TestStreamHubBroadcastsTakerBuyVolume(t *testing.T) {
	fake := &fakeQueryService{candles: map[string][]*cryptov1.Candle{
		"tenant-a": {testCandle(100)},
	}}
	hub := newStreamHub(&Gateway{query: fake, logger: testLogger()})
	defer hub.Stop()

	series := streamSeries{TenantID: "tenant-a", Symbol: "BTCUSDT", Interval: "1m"}
	client := newTestClient(series)
	hub.addClient(client)
	hub.fetchSeries(series)

	select {
	case msg := <-client.ch:
		var envelope struct {
			Data struct {
				Volume    float64 `json:"volume"`
				BuyVolume float64 `json:"buy_volume"`
				Symbol    string  `json:"symbol"`
			} `json:"data"`
		}
		if err := json.Unmarshal(msg, &envelope); err != nil {
			t.Fatalf("failed to unmarshal SSE message: %v", err)
		}
		if envelope.Data.BuyVolume != 0.4 || envelope.Data.Volume != 1 {
			t.Fatalf("expected the SSE candle to carry volume and taker-buy volume, got %s", msg)
		}
		if envelope.Data.Symbol != "BTCUSDT" {
			t.Fatalf("expected the series symbol, got %s", msg)
		}
	case <-time.After(time.Second):
		t.Fatal("client did not receive the candle")
	}
}

func TestStreamHubDeliversEachSeriesOfASetSubscription(t *testing.T) {
	hub := newTestStreamHub()
	btc := streamSeries{TenantID: "tenant-a", Symbol: "BTCUSDT", Interval: "1m"}
	eth := streamSeries{TenantID: "tenant-a", Symbol: "ETHUSDT", Interval: "1m"}

	both := newTestClient(btc, eth)
	onlyETH := newTestClient(eth)
	hub.addClient(both)
	hub.addClient(onlyETH)

	hub.broadcast(btc, "candle", map[string]any{"close": 100.0})
	assertReceivedValue(t, both, 100)
	select {
	case msg := <-onlyETH.ch:
		t.Fatalf("a client that did not request BTCUSDT received it: %s", msg)
	default:
	}

	hub.broadcast(eth, "candle", map[string]any{"close": 200.0})
	assertReceivedValue(t, both, 200)
	// onlyETH still holds the ETH payload above; drain it.
	select {
	case <-onlyETH.ch:
	case <-time.After(time.Second):
		t.Fatal("the ETH-only client did not receive its series")
	}

	hub.Stop()
}

func TestStreamHubPollsEachSeriesOfASetOnce(t *testing.T) {
	fake := &fakeQueryService{candles: map[string][]*cryptov1.Candle{"tenant-a": {testCandle(100)}}}
	hub := newStreamHub(&Gateway{query: fake, logger: testLogger()})
	defer hub.Stop()

	set := newTestClient(
		streamSeries{TenantID: "tenant-a", Symbol: "BTCUSDT", Interval: "1m"},
		streamSeries{TenantID: "tenant-a", Symbol: "ETHUSDT", Interval: "1m"},
	)
	hub.addClient(set)

	hub.fetchAll(streamChannelCandles)

	calls := fake.recordedCalls()
	if len(calls) != 2 {
		t.Fatalf("expected one query per distinct series, got %d: %+v", len(calls), calls)
	}
	seen := map[string]bool{}
	for _, call := range calls {
		seen[call.symbol] = true
	}
	if !seen["BTCUSDT"] || !seen["ETHUSDT"] {
		t.Fatalf("expected both set symbols to be polled, got %+v", calls)
	}
}

func TestStreamHubRemovesCursorsOnlyWhenTheLastSubscriberLeaves(t *testing.T) {
	hub := newTestStreamHub()
	btc := streamSeries{TenantID: "tenant-a", Symbol: "BTCUSDT", Interval: "1m"}
	eth := streamSeries{TenantID: "tenant-a", Symbol: "ETHUSDT", Interval: "1m"}

	set := newTestClient(btc, eth)
	single := newTestClient(eth)
	hub.addClient(set)
	hub.addClient(single)

	hub.removeClient(single)
	if _, ok := hub.cursors[eth]; !ok {
		t.Fatal("expected the ETH cursor to survive while the set client still subscribes")
	}

	hub.removeClient(set)
	if len(hub.cursors) != 0 {
		t.Fatalf("expected every cursor to be released, got %v", hub.cursors)
	}

	hub.Stop()
}

func TestStreamTokenRouteAcceptsASymbolSet(t *testing.T) {
	gw := New(nil, &config.Config{DevMode: true, StreamTokenSecret: "test-stream-token-secret"}, testLogger(), nil, nil)
	defer gw.streamHub.Stop()

	token := mintStreamTokenSet(t, gw, "tenant-a", []string{"BTCUSDT", "ETHUSDT"}, "1m")
	rr, cancel, done := connectStream(t, gw, "/v1/candles/stream?token="+url.QueryEscape(token)+"&symbols=BTCUSDT,ETHUSDT&interval=1m")
	waitForClients(t, gw.streamHub, 1)

	series := registeredSeries(gw.streamHub)
	if len(series) != 2 {
		t.Fatalf("expected one connection to carry two series, got %+v", series)
	}
	want := map[streamSeries]bool{
		{TenantID: "tenant-a", Symbol: "BTCUSDT", Interval: "1m"}: true,
		{TenantID: "tenant-a", Symbol: "ETHUSDT", Interval: "1m"}: true,
	}
	for _, s := range series {
		if !want[s] {
			t.Fatalf("unexpected subscription %+v", s)
		}
	}

	cancel()
	<-done
	if !strings.Contains(rr.Body.String(), "event: connected") {
		t.Fatal("expected the set stream to connect")
	}
	if !strings.Contains(rr.Body.String(), "BTCUSDT") || !strings.Contains(rr.Body.String(), "ETHUSDT") {
		t.Fatalf("expected the connected event to name both series, got %s", rr.Body.String())
	}
}

func TestStreamRouteStreamsEachRequestedSeries(t *testing.T) {
	fake := &fakeQueryService{candles: map[string][]*cryptov1.Candle{"tenant-a": {testCandle(100)}}}
	hub := newStreamHub(&Gateway{query: fake, logger: testLogger()})
	gw := &Gateway{streamHub: hub, logger: hub.logger}
	defer hub.Stop()

	req := httptest.NewRequest(http.MethodGet, "/v1/candles/stream?symbols=BTCUSDT,ETHUSDT&interval=1m", nil)
	req.Header.Set("X-Tenant-Id", "tenant-a")
	rr := httptest.NewRecorder()
	ctx, cancel := context.WithCancel(req.Context())
	req = req.WithContext(ctx)

	done := make(chan struct{})
	go func() {
		defer close(done)
		gw.handleSSE(rr, req)
	}()
	waitForClients(t, hub, 1)

	hub.broadcast(streamSeries{TenantID: "tenant-a", Symbol: "BTCUSDT", Interval: "1m"}, "candle", map[string]any{"close": 111.0, "symbol": "BTCUSDT"})
	hub.broadcast(streamSeries{TenantID: "tenant-a", Symbol: "ETHUSDT", Interval: "1m"}, "candle", map[string]any{"close": 222.0, "symbol": "ETHUSDT"})

	time.Sleep(100 * time.Millisecond)
	cancel()
	<-done

	body := rr.Body.String()
	if !strings.Contains(body, "111") || !strings.Contains(body, "222") {
		t.Fatalf("expected both series on one connection, got: %s", body)
	}
}

func TestStreamRouteResolvesSeriesFromTheToken(t *testing.T) {
	gw := New(nil, &config.Config{DevMode: true, StreamTokenSecret: "test-stream-token-secret"}, testLogger(), nil, nil)
	defer gw.streamHub.Stop()

	token := mintStreamTokenSet(t, gw, "tenant-a", []string{"BTCUSDT", "ETHUSDT"}, "5m")
	_, cancel, done := connectStream(t, gw, "/v1/candles/stream?token="+url.QueryEscape(token))
	waitForClients(t, gw.streamHub, 1)

	series := registeredSeries(gw.streamHub)
	if len(series) != 2 {
		t.Fatalf("expected the token's set to be used when no symbols are sent, got %+v", series)
	}
	for _, s := range series {
		if s.Interval != "5m" {
			t.Fatalf("expected the token's interval to apply, got %+v", s)
		}
	}

	cancel()
	<-done
}

func TestStreamRouteNarrowsTheSignedSet(t *testing.T) {
	gw := New(nil, &config.Config{DevMode: true, StreamTokenSecret: "test-stream-token-secret"}, testLogger(), nil, nil)
	defer gw.streamHub.Stop()

	token := mintStreamTokenSet(t, gw, "tenant-a", []string{"BTCUSDT", "ETHUSDT"}, "1m")
	_, cancel, done := connectStream(t, gw, "/v1/candles/stream?token="+url.QueryEscape(token)+"&symbols=BTCUSDT&interval=1m")
	waitForClients(t, gw.streamHub, 1)

	series := registeredSeries(gw.streamHub)
	if len(series) != 1 || series[0].Symbol != "BTCUSDT" {
		t.Fatalf("expected only the requested subset to be polled, got %+v", series)
	}

	cancel()
	<-done
}

func TestHandleSSEDedupesRequestedSymbols(t *testing.T) {
	hub := newTestStreamHub()
	gw := &Gateway{streamHub: hub, logger: hub.logger}
	defer hub.Stop()

	req := httptest.NewRequest(http.MethodGet, "/v1/candles/stream?symbols=BTCUSDT,%20BTCUSDT,btcusdt&interval=1m", nil)
	req.Header.Set("X-Tenant-Id", "tenant-a")
	rr := httptest.NewRecorder()
	ctx, cancel := context.WithCancel(req.Context())
	req = req.WithContext(ctx)

	done := make(chan struct{})
	go func() {
		defer close(done)
		gw.handleSSE(rr, req)
	}()
	waitForClients(t, hub, 1)

	if series := registeredSeries(hub); len(series) != 1 || series[0].Symbol != "BTCUSDT" {
		t.Fatalf("expected one deduplicated series, got %+v", series)
	}

	cancel()
	<-done
}

func TestHandleSSERejectsOversizedRequestedSet(t *testing.T) {
	hub := newTestStreamHub()
	gw := &Gateway{streamHub: hub, logger: hub.logger}
	defer hub.Stop()

	symbols := make([]string, maxStreamSymbols+1)
	for i := range symbols {
		symbols[i] = "SYM" + string(rune('A'+i))
	}
	req := httptest.NewRequest(http.MethodGet, "/v1/candles/stream?symbols="+url.QueryEscape(strings.Join(symbols, ","))+"&interval=1m", nil)
	req.Header.Set("X-Tenant-Id", "tenant-a")
	rr := httptest.NewRecorder()
	gw.handleSSE(rr, req)

	if rr.Code != http.StatusBadRequest {
		t.Fatalf("expected 400 for %d requested symbols, got %d", len(symbols), rr.Code)
	}
	if clients := len(hub.clients); clients != 0 {
		t.Fatalf("expected no subscription for a rejected set, got %d", clients)
	}
}

func TestStreamRouteRejectsSymbolOutsideTheTokenSet(t *testing.T) {
	gw := New(nil, &config.Config{DevMode: true, StreamTokenSecret: "test-stream-token-secret"}, testLogger(), nil, nil)
	defer gw.streamHub.Stop()

	token := mintStreamTokenSet(t, gw, "tenant-a", []string{"BTCUSDT"}, "1m")
	assertRejectedStream(t, gw, "/v1/candles/stream?token="+url.QueryEscape(token)+"&symbols=BTCUSDT,ETHUSDT&interval=1m")
}

func TestStreamTokenRouteRejectsOversizedSymbolSet(t *testing.T) {
	gw := New(nil, &config.Config{DevMode: true, StreamTokenSecret: "test-stream-token-secret"}, testLogger(), nil, nil)
	defer gw.streamHub.Stop()

	symbols := make([]string, maxStreamSymbols+1)
	for i := range symbols {
		symbols[i] = "SYM" + string(rune('A'+i))
	}
	req := httptest.NewRequest(http.MethodPost, "/v1/candles/stream-token?symbols="+url.QueryEscape(strings.Join(symbols, ","))+"&interval=1m", nil)
	req.Header.Set("X-Tenant-Id", "tenant-a")
	rr := httptest.NewRecorder()
	gw.ServeHTTP(rr, req)

	if rr.Code != http.StatusBadRequest {
		t.Fatalf("expected 400 for %d symbols, got %d", len(symbols), rr.Code)
	}
}

func TestStreamHubPollsDepthSeriesAndDedupes(t *testing.T) {
	fake := &fakeQueryService{depth: map[string][]*cryptov1.DepthSnapshot{
		"tenant-a": {
			{TsMs: 100, Source: "binance", Imbalance: 0.2,
				Bids: []*cryptov1.DepthLevel{{Price: 1, Size: 2}},
				Asks: []*cryptov1.DepthLevel{{Price: 3, Size: 4}}},
			{TsMs: 200, Source: "coinbase",
				Bids: []*cryptov1.DepthLevel{{Price: 5, Size: 6}},
				Asks: []*cryptov1.DepthLevel{{Price: 7, Size: 8}}},
		},
	}}
	hub := newStreamHub(&Gateway{query: fake, logger: testLogger()})
	defer hub.Stop()

	client := newTestClient(streamSeries{TenantID: "tenant-a", Symbol: "BTCUSDT", Channel: streamChannelDepth})
	hub.addClient(client)
	hub.fetchAll(streamChannelDepth)

	for i, message := range []struct{ ts, source string }{
		{`"ts_ms":100`, `"source":"binance"`},
		{`"ts_ms":200`, `"source":"coinbase"`},
	} {
		select {
		case msg := <-client.ch:
			for _, fragment := range []string{message.ts, message.source} {
				if !strings.Contains(string(msg), fragment) {
					t.Fatalf("message %d: expected %s in %s", i, fragment, msg)
				}
			}
		case <-time.After(time.Second):
			t.Fatalf("timed out waiting for depth message %d", i)
		}
	}

	// The same snapshots must not be delivered twice.
	hub.fetchAll(streamChannelDepth)
	select {
	case msg := <-client.ch:
		t.Fatalf("expected no duplicate depth event, got %s", msg)
	case <-time.After(50 * time.Millisecond):
	}

	calls := fake.recordedCalls()
	if len(calls) != 2 || calls[1].symbol != "BTCUSDT" {
		t.Fatalf("expected two depth polls for BTCUSDT, got %+v", calls)
	}
}

func TestDepthStreamRouteRegistersDepthSeries(t *testing.T) {
	gw := New(nil, &config.Config{DevMode: true, StreamTokenSecret: "test-stream-token-secret"}, testLogger(), nil, nil)
	defer gw.streamHub.Stop()

	// A token minted for an interval still authorizes a depth stream: depth
	// has no interval, so Verify is called without one.
	token := mintStreamTokenSet(t, gw, "tenant-a", []string{"BTCUSDT"}, "1m")
	rr, cancel, done := connectStream(t, gw, "/v1/depth/stream?token="+url.QueryEscape(token)+"&symbol=BTCUSDT")
	waitForClients(t, gw.streamHub, 1)

	series := registeredSeries(gw.streamHub)
	if len(series) != 1 || series[0].Channel != streamChannelDepth ||
		series[0].Interval != "" || series[0].Symbol != "BTCUSDT" {
		t.Fatalf("unexpected depth subscription: %+v", series)
	}

	cancel()
	<-done
	if !strings.Contains(rr.Body.String(), "event: connected") ||
		!strings.Contains(rr.Body.String(), `"channel":"depth"`) {
		t.Fatalf("expected the connected event to name the depth channel, got %s", rr.Body.String())
	}
}

func TestDepthStreamRouteForwardsSnapshots(t *testing.T) {
	fake := &fakeQueryService{depth: map[string][]*cryptov1.DepthSnapshot{
		"tenant-a": {{TsMs: 42, Source: "binance",
			Bids: []*cryptov1.DepthLevel{{Price: 100, Size: 2}},
			Asks: []*cryptov1.DepthLevel{{Price: 101, Size: 1}}}},
	}}
	hub := newStreamHub(&Gateway{query: fake, logger: testLogger()})
	gw := &Gateway{streamHub: hub, logger: hub.logger}
	defer hub.Stop()

	req := httptest.NewRequest(http.MethodGet, "/v1/depth/stream?symbol=BTCUSDT", nil)
	req.Header.Set("X-Tenant-Id", "tenant-a")
	rr := httptest.NewRecorder()
	ctx, cancel := context.WithCancel(req.Context())
	req = req.WithContext(ctx)

	done := make(chan struct{})
	go func() {
		defer close(done)
		gw.handleDepthSSE(rr, req)
	}()
	waitForClients(t, hub, 1)

	hub.fetchAll(streamChannelDepth)
	time.Sleep(100 * time.Millisecond)
	cancel()
	<-done

	body := rr.Body.String()
	if !strings.Contains(body, `"ts_ms":42`) || !strings.Contains(body, `"price":100`) {
		t.Fatalf("expected the depth snapshot on the stream, got %s", body)
	}
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

type queryCall struct {
	tenant   string
	symbol   string
	interval string
	from     int64
	to       int64
}

type fakeQueryService struct {
	mu      sync.Mutex
	calls   []queryCall
	candles map[string][]*cryptov1.Candle
	depth   map[string][]*cryptov1.DepthSnapshot
	err     error
}

func (f *fakeQueryService) GetCandles(_ context.Context, tenantID, symbol, interval string, from, to int64) ([]*cryptov1.Candle, error) {
	f.mu.Lock()
	f.calls = append(f.calls, queryCall{tenant: tenantID, symbol: symbol, interval: interval, from: from, to: to})
	f.mu.Unlock()
	if f.err != nil {
		return nil, f.err
	}
	return f.candles[tenantID], nil
}

func (f *fakeQueryService) GetIndicator(context.Context, string, string, string, string, int32) ([]*cryptov1.IndicatorPoint, error) {
	return nil, f.err
}

func (f *fakeQueryService) ListSymbols(context.Context, string) ([]string, error) {
	return nil, f.err
}

func (f *fakeQueryService) SearchSymbols(context.Context, string, string, int32) ([]*cryptov1.SymbolSummary, error) {
	return nil, f.err
}

func (f *fakeQueryService) GetDepth(_ context.Context, tenantID, symbol string, _ int32) ([]*cryptov1.DepthSnapshot, error) {
	f.mu.Lock()
	f.calls = append(f.calls, queryCall{tenant: tenantID, symbol: symbol})
	f.mu.Unlock()
	if f.err != nil {
		return nil, f.err
	}
	return f.depth[tenantID], nil
}

func (f *fakeQueryService) recordedCalls() []queryCall {
	f.mu.Lock()
	defer f.mu.Unlock()
	return append([]queryCall(nil), f.calls...)
}

func testCandle(close float64) *cryptov1.Candle {
	return &cryptov1.Candle{OpenTime: 1_800_000_000_000, Open: close, High: close, Low: close, Close: close, Volume: 1, BuyVolume: 0.4}
}

func testLogger() *slog.Logger {
	return slog.New(slog.NewTextHandler(&strings.Builder{}, &slog.HandlerOptions{Level: slog.LevelError}))
}

func newStreamHub(gw *Gateway) *StreamHub {
	return &StreamHub{
		gateway:    gw,
		clients:    make(map[*streamClient]struct{}),
		cursors:    make(map[streamSeries]time.Time),
		lastCandle: make(map[streamSeries]int64),
		lastDepth:  make(map[streamSeries]int64),
		logger:     gw.logger,
		stop:       make(chan struct{}),
	}
}

func newTestStreamHub() *StreamHub {
	logger := testLogger()
	return newStreamHub(&Gateway{logger: logger})
}

func newTestClient(series ...streamSeries) *streamClient {
	return &streamClient{ch: make(chan []byte, 64), cancel: make(chan struct{}), series: series}
}

func assertReceivedValue(t *testing.T, client *streamClient, closeValue float64) {
	t.Helper()
	select {
	case msg := <-client.ch:
		var envelope struct {
			Event string `json:"event"`
			Data  struct {
				Close     float64 `json:"close"`
				BuyVolume float64 `json:"buy_volume"`
			} `json:"data"`
		}
		if err := json.Unmarshal(msg, &envelope); err != nil {
			t.Fatalf("failed to unmarshal SSE message: %v", err)
		}
		if envelope.Event != "candle" || envelope.Data.Close != closeValue {
			t.Fatalf("expected candle close %v, got %s", closeValue, msg)
		}
	case <-time.After(time.Second):
		t.Fatalf("client did not receive candle close %v", closeValue)
	}
}

func assertContainsEvent(t *testing.T, msg []byte, eventType string) {
	t.Helper()
	var envelope map[string]any
	if err := json.Unmarshal(msg, &envelope); err != nil {
		t.Fatalf("failed to unmarshal SSE message: %v", err)
	}
	if envelope["event"] != eventType {
		t.Fatalf("expected event type %q, got %v", eventType, envelope["event"])
	}
}

func mintStreamToken(t *testing.T, gw *Gateway, tenantID, symbol, interval string) string {
	t.Helper()
	req := httptest.NewRequest(http.MethodPost, "/v1/candles/stream-token?symbol="+symbol+"&interval="+interval, nil)
	req.Header.Set("X-Tenant-Id", tenantID)
	rr := httptest.NewRecorder()
	gw.ServeHTTP(rr, req)
	if rr.Code != http.StatusOK {
		t.Fatalf("mint token: expected 200, got %d: %s", rr.Code, rr.Body.String())
	}
	var body struct {
		Token     string `json:"token"`
		ExpiresIn int    `json:"expires_in"`
	}
	if err := json.NewDecoder(rr.Body).Decode(&body); err != nil {
		t.Fatalf("decode token response: %v", err)
	}
	if body.Token == "" || body.ExpiresIn <= 0 {
		t.Fatalf("unexpected token response: %+v", body)
	}
	return body.Token
}

func mintStreamTokenSet(t *testing.T, gw *Gateway, tenantID string, symbols []string, interval string) string {
	t.Helper()
	req := httptest.NewRequest(http.MethodPost, "/v1/candles/stream-token?symbols="+url.QueryEscape(strings.Join(symbols, ","))+"&interval="+interval, nil)
	req.Header.Set("X-Tenant-Id", tenantID)
	rr := httptest.NewRecorder()
	gw.ServeHTTP(rr, req)
	if rr.Code != http.StatusOK {
		t.Fatalf("mint token: expected 200, got %d: %s", rr.Code, rr.Body.String())
	}
	var body struct {
		Token string `json:"token"`
	}
	if err := json.NewDecoder(rr.Body).Decode(&body); err != nil {
		t.Fatalf("decode token response: %v", err)
	}
	if body.Token == "" {
		t.Fatalf("unexpected token response: %+v", body)
	}
	return body.Token
}

func connectStream(t *testing.T, gw *Gateway, path string) (*httptest.ResponseRecorder, context.CancelFunc, chan struct{}) {
	t.Helper()
	req := httptest.NewRequest(http.MethodGet, path, nil)
	rr := httptest.NewRecorder()
	ctx, cancel := context.WithCancel(req.Context())
	req = req.WithContext(ctx)

	done := make(chan struct{})
	go func() {
		defer close(done)
		gw.ServeHTTP(rr, req)
	}()
	return rr, cancel, done
}

func assertRejectedStream(t *testing.T, gw *Gateway, path string) {
	t.Helper()
	req := httptest.NewRequest(http.MethodGet, path, nil)
	rr := httptest.NewRecorder()

	done := make(chan struct{})
	go func() {
		defer close(done)
		gw.ServeHTTP(rr, req)
	}()
	select {
	case <-done:
	case <-time.After(2 * time.Second):
		t.Fatalf("%s: expected the stream request to be rejected", path)
	}
	if rr.Code != http.StatusUnauthorized {
		t.Fatalf("%s: expected 401, got %d", path, rr.Code)
	}
}

func waitForClients(t *testing.T, hub *StreamHub, want int) {
	t.Helper()
	deadline := time.Now().Add(2 * time.Second)
	for time.Now().Before(deadline) {
		hub.mu.RLock()
		got := len(hub.clients)
		hub.mu.RUnlock()
		if got == want {
			return
		}
		time.Sleep(time.Millisecond)
	}
	hub.mu.RLock()
	got := len(hub.clients)
	hub.mu.RUnlock()
	t.Fatalf("expected %d SSE clients, got %d", want, got)
}

func registeredSeries(hub *StreamHub) []streamSeries {
	hub.mu.RLock()
	defer hub.mu.RUnlock()
	series := make([]streamSeries, 0, len(hub.clients))
	for client := range hub.clients {
		series = append(series, client.series...)
	}
	return series
}

// nonFlusherWriter wraps an http.ResponseWriter but does not implement http.Flusher.
type nonFlusherWriter struct {
	http.ResponseWriter
	status int
}

func (w *nonFlusherWriter) WriteHeader(code int) {
	w.status = code
	w.ResponseWriter.WriteHeader(code)
}
