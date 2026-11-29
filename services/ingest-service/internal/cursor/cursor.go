// Package cursor persists the last exchange trade identifier an ingest source
// has counted.
//
// Each source keeps an in-memory cursor, which is enough for one process but is
// lost on restart: Binance then seeds from the newest aggregate-trade id and
// every trade that happened while the service was down is skipped. A persisted
// cursor lets the REST poller resume from the last counted id, and lets a
// WebSocket stream ignore trades already folded into a candle.
package cursor

import (
	"context"
	"errors"
	"fmt"
	"strconv"
	"sync"
	"time"

	"github.com/redis/go-redis/v9"
)

// DefaultTTL bounds how long an idle cursor survives. Expiry only costs one
// re-seed from the provider's newest trade, so it can be generous.
const DefaultTTL = 7 * 24 * time.Hour

// ErrMissing is returned by a backing cache when the key does not exist.
var ErrMissing = errors.New("cursor not stored")

// Store remembers one trade cursor per provider series.
type Store interface {
	// Load returns the stored cursor and whether one existed. A missing
	// cursor is not an error.
	Load(ctx context.Context, source, symbol string) (int64, bool, error)
	// Save records the newest counted cursor for a series.
	Save(ctx context.Context, source, symbol string, value int64) error
}

// keyValue is the small Redis surface a RedisStore needs, kept separate so the
// store can be tested without a Redis server.
type keyValue interface {
	Get(ctx context.Context, key string) (string, error)
	Set(ctx context.Context, key, value string, ttl time.Duration) error
}

// RedisStore stores cursors in Redis beside the ingestion dedupe keys.
type RedisStore struct {
	kv     keyValue
	prefix string
	ttl    time.Duration
}

// NewRedisStore builds a store under prefix. A zero ttl uses DefaultTTL.
func NewRedisStore(client *redis.Client, prefix string, ttl time.Duration) *RedisStore {
	if ttl <= 0 {
		ttl = DefaultTTL
	}
	return &RedisStore{kv: redisKeyValue{client: client}, prefix: prefix, ttl: ttl}
}

// Load returns the persisted cursor for one series.
func (s *RedisStore) Load(ctx context.Context, source, symbol string) (int64, bool, error) {
	raw, err := s.kv.Get(ctx, s.key(source, symbol))
	if errors.Is(err, ErrMissing) {
		return 0, false, nil
	}
	if err != nil {
		return 0, false, fmt.Errorf("load %s cursor for %s: %w", source, symbol, err)
	}
	value, convErr := strconv.ParseInt(raw, 10, 64)
	if convErr != nil || value <= 0 {
		// A cursor we cannot trust is treated as absent so the source re-seeds
		// from the provider instead of replaying from an unknown id.
		return 0, false, nil
	}
	return value, true, nil
}

// Save records the newest counted cursor for one series.
func (s *RedisStore) Save(ctx context.Context, source, symbol string, value int64) error {
	if err := s.kv.Set(ctx, s.key(source, symbol), strconv.FormatInt(value, 10), s.ttl); err != nil {
		return fmt.Errorf("save %s cursor for %s: %w", source, symbol, err)
	}
	return nil
}

// key namespaces cursors by provider and series so Binance and Coinbase cannot
// overwrite each other's ids.
func (s *RedisStore) key(source, symbol string) string {
	return s.prefix + ":" + source + ":" + symbol
}

type redisKeyValue struct {
	client *redis.Client
}

func (r redisKeyValue) Get(ctx context.Context, key string) (string, error) {
	value, err := r.client.Get(ctx, key).Result()
	if errors.Is(err, redis.Nil) {
		return "", ErrMissing
	}
	return value, err
}

func (r redisKeyValue) Set(ctx context.Context, key, value string, ttl time.Duration) error {
	return r.client.Set(ctx, key, value, ttl).Err()
}

// MemoryStore is an in-memory Store used by tests and by a run without Redis.
type MemoryStore struct {
	mu     sync.Mutex
	values map[string]int64
}

// NewMemoryStore builds an empty in-memory store.
func NewMemoryStore() *MemoryStore {
	return &MemoryStore{values: map[string]int64{}}
}

// Load returns the in-memory cursor for one series.
func (m *MemoryStore) Load(_ context.Context, source, symbol string) (int64, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	value, ok := m.values[source+":"+symbol]
	return value, ok, nil
}

// Save records the in-memory cursor for one series.
func (m *MemoryStore) Save(_ context.Context, source, symbol string, value int64) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.values[source+":"+symbol] = value
	return nil
}
