package cursor

import (
	"context"
	"errors"
	"testing"
	"time"
)

type fakeKV struct {
	values map[string]string
	err    error
	ttl    time.Duration
}

func newFakeKV() *fakeKV {
	return &fakeKV{values: map[string]string{}}
}

func (f *fakeKV) Get(_ context.Context, key string) (string, error) {
	if f.err != nil {
		return "", f.err
	}
	value, ok := f.values[key]
	if !ok {
		return "", ErrMissing
	}
	return value, nil
}

func (f *fakeKV) Set(_ context.Context, key, value string, ttl time.Duration) error {
	if f.err != nil {
		return f.err
	}
	f.values[key] = value
	f.ttl = ttl
	return nil
}

func TestMemoryStoreRoundTrip(t *testing.T) {
	store := NewMemoryStore()
	ctx := context.Background()

	if _, ok, err := store.Load(ctx, "binance", "BTCUSDT"); err != nil || ok {
		t.Fatalf("expected no stored cursor, got ok=%v err=%v", ok, err)
	}
	if err := store.Save(ctx, "binance", "BTCUSDT", 42); err != nil {
		t.Fatalf("save: %v", err)
	}
	value, ok, err := store.Load(ctx, "binance", "BTCUSDT")
	if err != nil || !ok || value != 42 {
		t.Fatalf("expected 42, got value=%d ok=%v err=%v", value, ok, err)
	}
	// Providers are namespaced so one cannot overwrite the other's cursor.
	if _, ok, _ := store.Load(ctx, "coinbase", "BTCUSDT"); ok {
		t.Fatal("expected the coinbase cursor to be independent")
	}
}

func TestRedisStoreSavesUnderAProviderKey(t *testing.T) {
	kv := newFakeKV()
	store := &RedisStore{kv: kv, prefix: "ingest:cursor", ttl: 6 * time.Hour}

	if err := store.Save(context.Background(), "binance", "BTCUSDT", 900); err != nil {
		t.Fatalf("save: %v", err)
	}
	if got := kv.values["ingest:cursor:binance:BTCUSDT"]; got != "900" {
		t.Fatalf("unexpected stored value %q", got)
	}
	if kv.ttl != 6*time.Hour {
		t.Fatalf("expected the configured ttl, got %v", kv.ttl)
	}

	value, ok, err := store.Load(context.Background(), "binance", "BTCUSDT")
	if err != nil || !ok || value != 900 {
		t.Fatalf("expected 900, got value=%d ok=%v err=%v", value, ok, err)
	}
}

func TestRedisStoreTreatsAMissingCursorAsAbsent(t *testing.T) {
	store := &RedisStore{kv: newFakeKV(), prefix: "ingest:cursor"}

	value, ok, err := store.Load(context.Background(), "coinbase", "BTC-USD")
	if err != nil {
		t.Fatalf("expected no error for a missing cursor, got %v", err)
	}
	if ok || value != 0 {
		t.Fatalf("expected an absent cursor, got value=%d ok=%v", value, ok)
	}
}

func TestRedisStoreIgnoresACorruptCursor(t *testing.T) {
	kv := newFakeKV()
	kv.values["ingest:cursor:binance:BTCUSDT"] = "not-a-number"
	store := &RedisStore{kv: kv, prefix: "ingest:cursor"}

	// A cursor that cannot be parsed must not be trusted; the source re-seeds.
	value, ok, err := store.Load(context.Background(), "binance", "BTCUSDT")
	if err != nil || ok || value != 0 {
		t.Fatalf("expected a corrupt cursor to read as absent, got value=%d ok=%v err=%v", value, ok, err)
	}
}

func TestRedisStoreWrapsBackendErrors(t *testing.T) {
	store := &RedisStore{kv: &fakeKV{err: errors.New("redis down")}, prefix: "ingest:cursor"}

	if _, _, err := store.Load(context.Background(), "binance", "BTCUSDT"); err == nil {
		t.Fatal("expected a load error")
	}
	if err := store.Save(context.Background(), "binance", "BTCUSDT", 1); err == nil {
		t.Fatal("expected a save error")
	}
}
