package healthcheck

import (
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestRunSucceedsOnOK(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusOK)
	}))
	defer server.Close()

	if got := Run(server.URL); got != 0 {
		t.Fatalf("expected exit 0 for a healthy endpoint, got %d", got)
	}
}

func TestRunFailsOnErrorStatus(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusInternalServerError)
	}))
	defer server.Close()

	if got := Run(server.URL); got != 1 {
		t.Fatalf("expected exit 1 for a 500 endpoint, got %d", got)
	}
}

func TestRunFailsWhenUnreachable(t *testing.T) {
	// Port 1 on loopback refuses connections in practice.
	if got := Run("http://127.0.0.1:1/healthz"); got != 1 {
		t.Fatalf("expected exit 1 for an unreachable endpoint, got %d", got)
	}
}

func TestMaybeRunIgnoresOtherArguments(t *testing.T) {
	if MaybeRun([]string{"gateway", "-other"}, "http://127.0.0.1:1/") {
		t.Fatal("expected MaybeRun to report false without the healthcheck flag")
	}
}
