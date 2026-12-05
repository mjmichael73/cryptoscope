// Package coverage persists the market-source coverage status of the most
// recent ingest poll.
//
// Prometheus counters show how often a symbol was missed, but they reset with
// the process and cannot answer "which series is dark right now, since when,
// and why" after a restart. Each poll therefore also writes one small snapshot
// per (source, symbol) to Redis: the last outcome, the miss reason when there
// was one, and the poll time. The snapshot is an operator aid only — a write
// failure is logged by the caller and never fails a poll.
package coverage

import (
	"context"
	"errors"
	"fmt"
	"strconv"
	"sync"
	"time"

	"github.com/redis/go-redis/v9"
)

// DefaultTTL bounds how long a snapshot survives without a newer poll. A week
// keeps the last known state visible across a long outage without storing
// history forever; expiry only loses the explanation, not market data.
const DefaultTTL = 7 * 24 * time.Hour

// Coverage status values stored in a snapshot.
const (
	StatusOK      = "ok"
	StatusMissing = "missing"
)

// Snapshot is the last recorded coverage outcome for one source/symbol pair.
type Snapshot struct {
	Status    string
	Reason    string
	UpdatedAt time.Time
}

// Store remembers the newest coverage snapshot per provider/symbol.
type Store interface {
	// Record replaces the snapshot for one pair. reason explains a missing
	// outcome and is empty for an ok one.
	Record(ctx context.Context, source, symbol, status, reason string, at time.Time) error
	// Load returns the stored snapshot and whether one existed.
	Load(ctx context.Context, source, symbol string) (Snapshot, bool, error)
}

// hashClient is the small Redis surface a RedisStore needs, kept separate so
// the store can be tested without a Redis server.
type hashClient interface {
	HSet(ctx context.Context, key string, values ...interface{}) error
	HGetAll(ctx context.Context, key string) (map[string]string, error)
	Expire(ctx context.Context, key string, ttl time.Duration) error
}

// RedisStore stores snapshots as one hash per provider/symbol beside the
// ingestion dedupe keys and trade cursors.
type RedisStore struct {
	client hashClient
	prefix string
	ttl    time.Duration
}

// NewRedisStore builds a store under prefix. A zero ttl uses DefaultTTL.
func NewRedisStore(client *redis.Client, prefix string, ttl time.Duration) *RedisStore {
	if ttl <= 0 {
		ttl = DefaultTTL
	}
	return &RedisStore{client: redisHashClient{client: client}, prefix: prefix, ttl: ttl}
}

// Record replaces the snapshot for one pair and refreshes its TTL.
func (s *RedisStore) Record(ctx context.Context, source, symbol, status, reason string, at time.Time) error {
	key := s.key(source, symbol)
	if err := s.client.HSet(ctx, key,
		"status", status,
		"reason", reason,
		"updated_at_unix", strconv.FormatInt(at.Unix(), 10),
	); err != nil {
		return fmt.Errorf("record %s coverage for %s: %w", source, symbol, err)
	}
	if err := s.client.Expire(ctx, key, s.ttl); err != nil {
		return fmt.Errorf("expire %s coverage for %s: %w", source, symbol, err)
	}
	return nil
}

// Load returns the stored snapshot for one pair.
func (s *RedisStore) Load(ctx context.Context, source, symbol string) (Snapshot, bool, error) {
	fields, err := s.client.HGetAll(ctx, s.key(source, symbol))
	if err != nil {
		return Snapshot{}, false, fmt.Errorf("load %s coverage for %s: %w", source, symbol, err)
	}
	status, ok := fields["status"]
	if !ok || status == "" {
		return Snapshot{}, false, nil
	}
	unix, err := strconv.ParseInt(fields["updated_at_unix"], 10, 64)
	if err != nil {
		// A snapshot we cannot date is treated as absent rather than shown
		// with a fabricated timestamp.
		return Snapshot{}, false, nil
	}
	return Snapshot{
		Status:    status,
		Reason:    fields["reason"],
		UpdatedAt: time.Unix(unix, 0).UTC(),
	}, true, nil
}

// key namespaces snapshots by provider and symbol so venues cannot overwrite
// each other's last outcome.
func (s *RedisStore) key(source, symbol string) string {
	return s.prefix + ":" + source + ":" + symbol
}

type redisHashClient struct {
	client *redis.Client
}

func (r redisHashClient) HSet(ctx context.Context, key string, values ...interface{}) error {
	return r.client.HSet(ctx, key, values...).Err()
}

func (r redisHashClient) HGetAll(ctx context.Context, key string) (map[string]string, error) {
	values, err := r.client.HGetAll(ctx, key).Result()
	if errors.Is(err, redis.Nil) {
		return nil, nil
	}
	return values, err
}

func (r redisHashClient) Expire(ctx context.Context, key string, ttl time.Duration) error {
	return r.client.Expire(ctx, key, ttl).Err()
}

// MemoryStore is an in-memory Store used by tests and by a run without Redis.
type MemoryStore struct {
	mu        sync.Mutex
	snapshots map[string]Snapshot
}

// NewMemoryStore builds an empty in-memory store.
func NewMemoryStore() *MemoryStore {
	return &MemoryStore{snapshots: map[string]Snapshot{}}
}

// Record replaces the snapshot for one pair.
func (m *MemoryStore) Record(_ context.Context, source, symbol, status, reason string, at time.Time) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.snapshots[source+":"+symbol] = Snapshot{Status: status, Reason: reason, UpdatedAt: at}
	return nil
}

// Load returns the stored snapshot for one pair.
func (m *MemoryStore) Load(_ context.Context, source, symbol string) (Snapshot, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	snapshot, ok := m.snapshots[source+":"+symbol]
	return snapshot, ok, nil
}
