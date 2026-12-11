package metrics

import (
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

func TestNewServer(t *testing.T) {
	s := NewServer(":9999")
	if s == nil {
		t.Fatal("expected non-nil server")
	}
}

func TestNewServerEmptyAddr(t *testing.T) {
	s := NewServer("")
	if s == nil {
		t.Fatal("expected non-nil server")
	}
}

func TestNewServerRegistersCollectors(t *testing.T) {
	s := NewServer("127.0.0.1:0")
	families, err := s.Registry.Gather()
	if err != nil {
		t.Fatal(err)
	}
	if len(families) == 0 {
		t.Fatal("expected the Go and process collectors to be registered")
	}
}

func TestMetricsHandlerServesPrometheusText(t *testing.T) {
	s := NewServer(":0")
	server := httptest.NewServer(s.http.Handler)
	defer server.Close()

	resp, err := http.Get(server.URL + "/metrics")
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(resp.Body)
	if err != nil {
		t.Fatal(err)
	}
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("expected 200, got %d", resp.StatusCode)
	}
	if !strings.Contains(string(body), "go_goroutines") {
		t.Fatal("expected the Prometheus exposition format with Go runtime metrics")
	}
}

func TestStartServesAndCloseStops(t *testing.T) {
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	addr := listener.Addr().String()
	_ = listener.Close()

	s := NewServer(addr)
	done := make(chan error, 1)
	go func() { done <- s.Start() }()

	var resp *http.Response
	for i := 0; i < 50; i++ {
		if resp, err = http.Get("http://" + addr + "/metrics"); err == nil {
			break
		}
		time.Sleep(20 * time.Millisecond)
	}
	if err != nil {
		t.Fatalf("metrics server never became reachable: %v", err)
	}
	_ = resp.Body.Close()

	if err := s.Close(); err != nil {
		t.Fatal(err)
	}
	if err := <-done; err != nil {
		t.Fatalf("Start should return nil after Close, got %v", err)
	}
}
