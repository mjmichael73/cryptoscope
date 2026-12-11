package ratelimit

import (
	"context"
	"fmt"
	"os"
	"testing"
	"time"

	"github.com/redis/go-redis/v9"
)

func TestNew(t *testing.T) {
	l := New(nil, 120, 40)
	if l == nil {
		t.Fatal("expected non-nil limiter")
	}
	if l.capacity != 40 {
		t.Fatalf("expected capacity 40, got %d", l.capacity)
	}
	if l.refill != 2.0 {
		t.Fatalf("expected refill 2.0, got %f", l.refill)
	}
}

func TestNewZeroValues(t *testing.T) {
	l := New(nil, 0, 0)
	if l.capacity != 0 {
		t.Fatalf("expected capacity 0, got %d", l.capacity)
	}
}

func TestNewCalculatesRefillCorrectly(t *testing.T) {
	l := New(&redis.Client{}, 60, 10)
	if l.capacity != 10 {
		t.Fatalf("expected capacity 10, got %d", l.capacity)
	}
	if l.refill != 1.0 {
		t.Fatalf("expected refill 1.0 (60/60), got %f", l.refill)
	}
}

func TestNewCalculatesRefillFor200PerMin(t *testing.T) {
	l := New(&redis.Client{}, 200, 50)
	if l.capacity != 50 {
		t.Fatalf("expected capacity 50, got %d", l.capacity)
	}
	if l.refill != 200.0/60.0 {
		t.Fatalf("expected refill %f, got %f", 200.0/60.0, l.refill)
	}
}

// newTestLimiter returns a limiter backed by the Redis from the test stack and
// a bucket key unique to this run, so leftover state from earlier runs cannot
// leak in. The tests skip when REDIS_ADDR is unset.
func newTestLimiter(t *testing.T, perMinute, burst int) (*Limiter, *redis.Client, string, context.Context) {
	t.Helper()
	addr := os.Getenv("REDIS_ADDR")
	if addr == "" {
		t.Skip("REDIS_ADDR is not set; run through make test-libs-go")
	}
	client := redis.NewClient(&redis.Options{Addr: addr})
	t.Cleanup(func() { _ = client.Close() })
	key := fmt.Sprintf("%s:%d", t.Name(), time.Now().UnixNano())
	return New(client, perMinute, burst), client, key, context.Background()
}

func TestAllowConsumesBurst(t *testing.T) {
	limiter, _, key, ctx := newTestLimiter(t, 60, 3)

	for i := 0; i < 3; i++ {
		ok, err := limiter.Allow(ctx, key)
		if err != nil || !ok {
			t.Fatalf("request %d should pass: ok=%v err=%v", i, ok, err)
		}
	}
	if ok, err := limiter.Allow(ctx, key); err != nil || ok {
		t.Fatalf("burst must be exhausted: ok=%v err=%v", ok, err)
	}
}

func TestRefillAfterElapsedTime(t *testing.T) {
	// 6000 requests per minute is 100 tokens per second, so rewinding the
	// bucket timestamp by one second guarantees a refill.
	limiter, client, key, ctx := newTestLimiter(t, 6000, 1)

	if ok, err := limiter.Allow(ctx, key); err != nil || !ok {
		t.Fatalf("first request: ok=%v err=%v", ok, err)
	}
	if ok, err := limiter.Allow(ctx, key); err != nil || ok {
		t.Fatalf("second request must be denied: ok=%v err=%v", ok, err)
	}

	if err := client.HSet(ctx, "ratelimit:"+key, "ts", time.Now().UnixMilli()-1000).Err(); err != nil {
		t.Fatal(err)
	}
	if ok, err := limiter.Allow(ctx, key); err != nil || !ok {
		t.Fatalf("bucket should have refilled: ok=%v err=%v", ok, err)
	}
}

func TestSeparateKeysHaveSeparateBuckets(t *testing.T) {
	limiter, _, key, ctx := newTestLimiter(t, 60, 1)

	if ok, err := limiter.Allow(ctx, key); err != nil || !ok {
		t.Fatalf("first key: ok=%v err=%v", ok, err)
	}
	if ok, err := limiter.Allow(ctx, key); err != nil || ok {
		t.Fatalf("first key must be exhausted: ok=%v err=%v", ok, err)
	}
	if ok, err := limiter.Allow(ctx, key+"-other"); err != nil || !ok {
		t.Fatalf("a different key has its own bucket: ok=%v err=%v", ok, err)
	}
}

func TestAllowReturnsRedisErrors(t *testing.T) {
	client := redis.NewClient(&redis.Options{
		Addr:        "127.0.0.1:1",
		DialTimeout: 50 * time.Millisecond,
		MaxRetries:  -1,
	})
	t.Cleanup(func() { _ = client.Close() })

	if _, err := New(client, 60, 1).Allow(context.Background(), "unreachable"); err == nil {
		t.Fatal("expected a Redis connection error")
	}
}
