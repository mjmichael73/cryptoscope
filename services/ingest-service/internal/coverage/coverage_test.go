package coverage

import (
	"context"
	"errors"
	"os"
	"strconv"
	"testing"
	"time"

	"github.com/redis/go-redis/v9"
)

type fakeHash struct {
	fields    map[string]map[string]string
	ttls      map[string]time.Duration
	err       error
	expireErr error
}

func newFakeHash() *fakeHash {
	return &fakeHash{
		fields: map[string]map[string]string{},
		ttls:   map[string]time.Duration{},
	}
}

func (f *fakeHash) HSet(_ context.Context, key string, values ...interface{}) error {
	if f.err != nil {
		return f.err
	}
	hash := f.fields[key]
	if hash == nil {
		hash = map[string]string{}
		f.fields[key] = hash
	}
	for i := 0; i+1 < len(values); i += 2 {
		field, _ := values[i].(string)
		value, _ := values[i+1].(string)
		hash[field] = value
	}
	return nil
}

func (f *fakeHash) HGetAll(_ context.Context, key string) (map[string]string, error) {
	if f.err != nil {
		return nil, f.err
	}
	return f.fields[key], nil
}

func (f *fakeHash) Expire(_ context.Context, key string, ttl time.Duration) error {
	if f.err != nil {
		return f.err
	}
	if f.expireErr != nil {
		return f.expireErr
	}
	f.ttls[key] = ttl
	return nil
}

func TestRedisStoreRoundTripsASnapshot(t *testing.T) {
	fake := newFakeHash()
	store := &RedisStore{client: fake, prefix: "ingest:coverage", ttl: time.Hour}
	at := time.Unix(1_700_000_000, 0).UTC()

	if err := store.Record(context.Background(), "binance", "ETHUSDT", StatusMissing, "not_listed", at); err != nil {
		t.Fatalf("record: %v", err)
	}
	snapshot, ok, err := store.Load(context.Background(), "binance", "ETHUSDT")
	if err != nil || !ok {
		t.Fatalf("load: ok=%v err=%v", ok, err)
	}
	if snapshot.Status != StatusMissing || snapshot.Reason != "not_listed" || !snapshot.UpdatedAt.Equal(at) {
		t.Fatalf("unexpected snapshot: %+v", snapshot)
	}
	if got := fake.ttls["ingest:coverage:binance:ETHUSDT"]; got != time.Hour {
		t.Fatalf("expected TTL refreshed to 1h, got %v", got)
	}
}

func TestRedisStoreMissingKeyIsAbsentNotAnError(t *testing.T) {
	store := &RedisStore{client: newFakeHash(), prefix: "ingest:coverage", ttl: time.Hour}

	_, ok, err := store.Load(context.Background(), "binance", "NOPE")
	if err != nil || ok {
		t.Fatalf("expected absent snapshot, got ok=%v err=%v", ok, err)
	}
}

func TestRedisStoreReportsClientFailures(t *testing.T) {
	fake := newFakeHash()
	fake.err = errors.New("redis down")
	store := &RedisStore{client: fake, prefix: "ingest:coverage", ttl: time.Hour}

	if err := store.Record(context.Background(), "binance", "ETHUSDT", StatusOK, "", time.Now()); err == nil {
		t.Fatal("expected record to report the client failure")
	}
	if _, _, err := store.Load(context.Background(), "binance", "ETHUSDT"); err == nil {
		t.Fatal("expected load to report the client failure")
	}
}

func TestMemoryStoreRoundTrips(t *testing.T) {
	store := NewMemoryStore()
	at := time.Unix(1_700_000_000, 0).UTC()

	if err := store.Record(context.Background(), "coinbase", "BTCUSD", StatusOK, "", at); err != nil {
		t.Fatalf("record: %v", err)
	}
	snapshot, ok, err := store.Load(context.Background(), "coinbase", "BTCUSD")
	if err != nil || !ok || snapshot.Status != StatusOK {
		t.Fatalf("unexpected load: %+v ok=%v err=%v", snapshot, ok, err)
	}
}

func TestNewRedisStoreDefaultsTTL(t *testing.T) {
	store := NewRedisStore(nil, "ingest:coverage", 0)
	if store.ttl != DefaultTTL {
		t.Fatalf("expected the default TTL, got %v", store.ttl)
	}
}

func TestRedisStoreUndatedSnapshotIsAbsent(t *testing.T) {
	fake := newFakeHash()
	fake.fields["ingest:coverage:binance:ETHUSDT"] = map[string]string{
		"status": StatusOK, "updated_at_unix": "not-a-number",
	}
	store := &RedisStore{client: fake, prefix: "ingest:coverage", ttl: time.Hour}

	if _, ok, err := store.Load(context.Background(), "binance", "ETHUSDT"); err != nil || ok {
		t.Fatalf("expected an undated snapshot to be absent, got ok=%v err=%v", ok, err)
	}
}

func TestRedisStoreEmptyStatusIsAbsent(t *testing.T) {
	fake := newFakeHash()
	fake.fields["ingest:coverage:binance:ETHUSDT"] = map[string]string{"status": ""}
	store := &RedisStore{client: fake, prefix: "ingest:coverage", ttl: time.Hour}

	if _, ok, err := store.Load(context.Background(), "binance", "ETHUSDT"); err != nil || ok {
		t.Fatalf("expected an empty status to be absent, got ok=%v err=%v", ok, err)
	}
}

func TestRedisStoreReportsExpireFailure(t *testing.T) {
	fake := newFakeHash()
	fake.expireErr = errors.New("redis down")
	store := &RedisStore{client: fake, prefix: "ingest:coverage", ttl: time.Hour}

	if err := store.Record(context.Background(), "binance", "ETHUSDT", StatusOK, "", time.Now()); err == nil {
		t.Fatal("expected the TTL failure to surface")
	}
}

func TestRedisHashClientAgainstRedis(t *testing.T) {
	addr := os.Getenv("REDIS_ADDR")
	if addr == "" {
		t.Skip("REDIS_ADDR is not set; run through make test-ingest")
	}
	client := redis.NewClient(&redis.Options{Addr: addr})
	t.Cleanup(func() { _ = client.Close() })
	ctx := context.Background()
	key := "test:coverage:" + strconv.FormatInt(time.Now().UnixNano(), 10)
	t.Cleanup(func() { _ = client.Del(ctx, key) })

	kv := redisHashClient{client: client}
	if err := kv.HSet(ctx, key, "status", StatusOK, "reason", ""); err != nil {
		t.Fatal(err)
	}
	fields, err := kv.HGetAll(ctx, key)
	if err != nil || fields["status"] != StatusOK {
		t.Fatalf("expected the written fields, got %v err=%v", fields, err)
	}
	if err := kv.Expire(ctx, key, time.Minute); err != nil {
		t.Fatal(err)
	}
}
