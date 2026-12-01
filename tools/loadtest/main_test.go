package main

import (
	"context"
	"fmt"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"
)

func testConfig(base string) config {
	return config{
		Base:        base,
		Symbol:      "BTCUSDT",
		Interval:    "1m",
		Duration:    200 * time.Millisecond,
		Concurrency: 2,
		Scenario:    "api",
		Timeout:     2 * time.Second,
	}
}

func TestRunAPIRecordsEveryEndpoint(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"candles":[]}`))
	}))
	defer server.Close()

	rep, err := run(context.Background(), server.Client(), testConfig(server.URL))
	if err != nil {
		t.Fatalf("run: %v", err)
	}
	if len(rep.Endpoints) != 3 {
		t.Fatalf("expected three endpoints, got %+v", rep.Endpoints)
	}
	for _, endpoint := range rep.Endpoints {
		if endpoint.Requests == 0 {
			t.Fatalf("endpoint %s was never called", endpoint.Name)
		}
		if endpoint.Errors != 0 {
			t.Fatalf("endpoint %s recorded errors: %+v", endpoint.Name, endpoint)
		}
		if endpoint.P95Ms < endpoint.P50Ms {
			t.Fatalf("endpoint %s has p95 below p50: %+v", endpoint.Name, endpoint)
		}
		if endpoint.StatusCodes[http.StatusOK] == 0 {
			t.Fatalf("endpoint %s did not record its 200s: %+v", endpoint.Name, endpoint.StatusCodes)
		}
	}
}

func TestRunAPICountsFailures(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusInternalServerError)
	}))
	defer server.Close()

	rep, err := run(context.Background(), server.Client(), testConfig(server.URL))
	if err != nil {
		t.Fatalf("run: %v", err)
	}
	var errors int64
	for _, endpoint := range rep.Endpoints {
		errors += endpoint.Errors
	}
	if errors == 0 {
		t.Fatal("expected 5xx responses to be counted as errors")
	}
}

func TestRunAPISeparatesRateLimitingFromErrors(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusTooManyRequests)
	}))
	defer server.Close()

	rep, err := run(context.Background(), server.Client(), testConfig(server.URL))
	if err != nil {
		t.Fatalf("run: %v", err)
	}
	for _, endpoint := range rep.Endpoints {
		if endpoint.Errors != 0 {
			t.Fatalf("429 must not count as a server error: %+v", endpoint)
		}
		if endpoint.RateLimited == 0 {
			t.Fatalf("expected the 429 responses to be counted: %+v", endpoint)
		}
	}
}

func TestPercentiles(t *testing.T) {
	samples := []time.Duration{}
	for i := 1; i <= 100; i++ {
		samples = append(samples, time.Duration(i)*time.Millisecond)
	}
	p50, p95, p99 := percentiles(samples)
	if p50 < 50 || p50 > 51 {
		t.Fatalf("unexpected p50: %v", p50)
	}
	if p95 < 95 || p95 > 96 {
		t.Fatalf("unexpected p95: %v", p95)
	}
	if p99 < 99 || p99 > 100 {
		t.Fatalf("unexpected p99: %v", p99)
	}
	if p50, p95, p99 := percentiles(nil); p50 != 0 || p95 != 0 || p99 != 0 {
		t.Fatal("expected zeroes for no samples")
	}
}

func TestRunStreamCountsEvents(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/v1/candles/stream-token":
			_, _ = w.Write([]byte(`{"token":"signed"}`))
		case "/v1/candles/stream":
			if r.URL.Query().Get("token") != "signed" {
				http.Error(w, "bad token", http.StatusUnauthorized)
				return
			}
			flusher := w.(http.Flusher)
			w.Header().Set("Content-Type", "text/event-stream")
			for i := 0; i < 5; i++ {
				fmt.Fprint(w, "event: candle\ndata: {\"close\":1}\n\n")
				flusher.Flush()
			}
		default:
			http.NotFound(w, r)
		}
	}))
	defer server.Close()

	cfg := testConfig(server.URL)
	cfg.Scenario = "stream"
	cfg.Duration = 500 * time.Millisecond
	cfg.Concurrency = 1
	rep, err := run(context.Background(), server.Client(), cfg)
	if err != nil {
		t.Fatalf("run: %v", err)
	}
	if rep.Stream == nil || rep.Stream.Connections == 0 {
		t.Fatalf("expected a connection, got %+v", rep.Stream)
	}
	if rep.Stream.Events == 0 {
		t.Fatal("expected data lines to be counted as events")
	}
}
