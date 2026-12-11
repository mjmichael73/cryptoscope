package idempotency

import (
	"context"
	"fmt"
	"os"
	"testing"
	"time"

	"github.com/redis/go-redis/v9"
)

func TestNewStore(t *testing.T) {
	s := NewStore(nil, "test", time.Hour)
	if s == nil {
		t.Fatal("expected non-nil store")
	}
	if s.prefix != "test" {
		t.Fatalf("expected prefix test, got %s", s.prefix)
	}
	if s.ttl != time.Hour {
		t.Fatalf("expected ttl 1h, got %v", s.ttl)
	}
}

func TestStorePrefixInKey(t *testing.T) {
	s := NewStore(nil, "myapp", time.Hour)
	if s.prefix != "myapp" {
		t.Fatalf("expected prefix myapp, got %s", s.prefix)
	}
}

func TestStoreDefaultTTL(t *testing.T) {
	s := NewStore(nil, "test", 24*time.Hour)
	if s.ttl != 24*time.Hour {
		t.Fatalf("expected ttl 24h, got %v", s.ttl)
	}
}

// newTestStore returns a store backed by the Redis from the test stack. The
// tests skip when REDIS_ADDR is unset so a plain `go test` on a laptop works.
func newTestStore(t *testing.T) (*Store, context.Context) {
	t.Helper()
	addr := os.Getenv("REDIS_ADDR")
	if addr == "" {
		t.Skip("REDIS_ADDR is not set; run through make test-libs-go")
	}
	client := redis.NewClient(&redis.Options{Addr: addr})
	t.Cleanup(func() { _ = client.Close() })
	prefix := fmt.Sprintf("test:idem:%s:%d", t.Name(), time.Now().UnixNano())
	return NewStore(client, prefix, time.Minute), context.Background()
}

func TestClaimIsExclusive(t *testing.T) {
	store, ctx := newTestStore(t)

	token, ok, err := store.Claim(ctx, "key")
	if err != nil || !ok || token == "" {
		t.Fatalf("first claim: token=%q ok=%v err=%v", token, ok, err)
	}
	if _, ok, err := store.Claim(ctx, "key"); err != nil || ok {
		t.Fatalf("second claim must be refused, got ok=%v err=%v", ok, err)
	}
}

func TestConfirmedKeyStaysClaimed(t *testing.T) {
	store, ctx := newTestStore(t)

	token, ok, err := store.Claim(ctx, "key")
	if err != nil || !ok {
		t.Fatalf("claim: ok=%v err=%v", ok, err)
	}
	if err := store.Confirm(ctx, "key", token); err != nil {
		t.Fatal(err)
	}
	if _, ok, err := store.Claim(ctx, "key"); err != nil || ok {
		t.Fatalf("confirmed key must not be claimable, got ok=%v err=%v", ok, err)
	}
}

func TestReleaseAllowsReclaim(t *testing.T) {
	store, ctx := newTestStore(t)

	first, ok, err := store.Claim(ctx, "key")
	if err != nil || !ok {
		t.Fatalf("claim: ok=%v err=%v", ok, err)
	}
	if err := store.Release(ctx, "key", first); err != nil {
		t.Fatal(err)
	}
	second, ok, err := store.Claim(ctx, "key")
	if err != nil || !ok {
		t.Fatalf("reclaim after release: ok=%v err=%v", ok, err)
	}
	if second == first {
		t.Fatal("expected a fresh claim token")
	}
}

func TestStaleTokenCannotRelease(t *testing.T) {
	store, ctx := newTestStore(t)

	first, ok, err := store.Claim(ctx, "key")
	if err != nil || !ok {
		t.Fatalf("claim: ok=%v err=%v", ok, err)
	}
	if err := store.Release(ctx, "key", first); err != nil {
		t.Fatal(err)
	}
	second, ok, err := store.Claim(ctx, "key")
	if err != nil || !ok {
		t.Fatalf("reclaim: ok=%v err=%v", ok, err)
	}

	// A worker that lost its claim must not free the newer worker's claim.
	if err := store.Release(ctx, "key", first); err != nil {
		t.Fatal(err)
	}
	if _, ok, err := store.Claim(ctx, "key"); err != nil || ok {
		t.Fatalf("stale release must not free the new claim, got ok=%v err=%v", ok, err)
	}
	if err := store.Release(ctx, "key", second); err != nil {
		t.Fatal(err)
	}
}

func TestRememberAndRecall(t *testing.T) {
	store, ctx := newTestStore(t)

	if _, found, err := store.Recall(ctx, "cmd"); err != nil || found {
		t.Fatalf("recall before remember: found=%v err=%v", found, err)
	}
	if err := store.Remember(ctx, "cmd", `{"id":"1"}`); err != nil {
		t.Fatal(err)
	}
	value, found, err := store.Recall(ctx, "cmd")
	if err != nil || !found || value != `{"id":"1"}` {
		t.Fatalf("recall after remember: value=%q found=%v err=%v", value, found, err)
	}
}

func TestClaimAndResultKeysDoNotCollide(t *testing.T) {
	store, ctx := newTestStore(t)

	if _, ok, err := store.Claim(ctx, "same"); err != nil || !ok {
		t.Fatalf("claim: ok=%v err=%v", ok, err)
	}
	if err := store.Remember(ctx, "same", "result"); err != nil {
		t.Fatal(err)
	}
	if value, found, err := store.Recall(ctx, "same"); err != nil || !found || value != "result" {
		t.Fatalf("the result key must be independent of the claim key: value=%q found=%v err=%v", value, found, err)
	}
}
