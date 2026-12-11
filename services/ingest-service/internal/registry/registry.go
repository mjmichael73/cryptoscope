// Package registry tracks the market symbols ingest subscribes to.
//
// The set is the configured defaults merged with the symbols administrators
// register at runtime (written to a Redis set by the gateway). The running
// ingestion worker is restarted whenever the set changes, so a newly added
// market pair starts streaming without a process restart.
package registry

import (
	"context"
	"log/slog"
	"sort"
	"strings"
	"time"

	"github.com/redis/go-redis/v9"
)

// RegisteredSymbolsKey is the Redis set holding the symbols added at runtime.
const RegisteredSymbolsKey = "cryptoscope:ingest:registered_symbols"

// Normalize upper-cases, trims, drops empty and duplicate values, and sorts the
// result so two equal sets always compare equal.
func Normalize(values []string) []string {
	seen := make(map[string]struct{}, len(values))
	result := make([]string, 0, len(values))
	for _, value := range values {
		symbol := strings.ToUpper(strings.TrimSpace(value))
		if symbol == "" {
			continue
		}
		if _, ok := seen[symbol]; ok {
			continue
		}
		seen[symbol] = struct{}{}
		result = append(result, symbol)
	}
	sort.Strings(result)
	return result
}

// Same reports whether two normalized symbol lists are equal.
func Same(left, right []string) bool {
	if len(left) != len(right) {
		return false
	}
	for i := range left {
		if left[i] != right[i] {
			return false
		}
	}
	return true
}

// SetStore is the Redis set surface the registry needs, kept small so tests
// can substitute an in-memory implementation.
type SetStore interface {
	Add(ctx context.Context, key string, members ...string) error
	Members(ctx context.Context, key string) ([]string, error)
}

// RedisSet adapts a Redis client to SetStore.
type RedisSet struct {
	Client *redis.Client
}

// Add inserts members into the set at key.
func (r RedisSet) Add(ctx context.Context, key string, members ...string) error {
	values := make([]any, len(members))
	for i, member := range members {
		values[i] = member
	}
	return r.Client.SAdd(ctx, key, values...).Err()
}

// Members returns every member of the set at key.
func (r RedisSet) Members(ctx context.Context, key string) ([]string, error) {
	return r.Client.SMembers(ctx, key).Result()
}

// Registry merges the configured default symbols with the registered set.
type Registry struct {
	store    SetStore
	defaults []string
}

// New builds a Registry over store with the configured default symbols.
func New(store SetStore, defaults []string) *Registry {
	return &Registry{store: store, defaults: defaults}
}

// Seed registers symbols in the shared set, attempting every symbol and
// returning the first error. Seeding is best-effort: the caller logs a failure
// and ingestion proceeds with what is already registered.
func (r *Registry) Seed(ctx context.Context, symbols []string) error {
	var firstErr error
	for _, symbol := range symbols {
		if err := r.store.Add(ctx, RegisteredSymbolsKey, symbol); err != nil && firstErr == nil {
			firstErr = err
		}
	}
	return firstErr
}

// Read returns the configured defaults merged with the registered set,
// normalized.
func (r *Registry) Read(ctx context.Context) ([]string, error) {
	registered, err := r.store.Members(ctx, RegisteredSymbolsKey)
	if err != nil {
		return nil, err
	}
	return Normalize(append(append([]string(nil), r.defaults...), registered...)), nil
}

// Load reads the symbol set, falling back to the normalized defaults when the
// store is unavailable.
func (r *Registry) Load(ctx context.Context) []string {
	symbols, err := r.Read(ctx)
	if err != nil {
		return Normalize(r.defaults)
	}
	return symbols
}

// Run executes run with the current symbol set and restarts it whenever the
// registered set changes. Adding a symbol cancels the current worker and starts
// it again with the new set; WebSocket transports therefore reconnect with an
// updated subscription.
func (r *Registry) Run(
	ctx context.Context,
	logger *slog.Logger,
	refresh time.Duration,
	run func(context.Context, []string) error,
) error {
	symbols := r.Load(ctx)
	for {
		runCtx, cancel := context.WithCancel(ctx)
		done := make(chan error, 1)
		go func(current []string) { done <- run(runCtx, current) }(symbols)
		ticker := time.NewTicker(refresh)
		restart := false
		for !restart {
			select {
			case <-ctx.Done():
				ticker.Stop()
				cancel()
				<-done
				return ctx.Err()
			case err := <-done:
				ticker.Stop()
				cancel()
				return err
			case <-ticker.C:
				next, err := r.Read(ctx)
				if err != nil {
					logger.Warn("could not refresh registered market symbols", "error", err)
					continue
				}
				if Same(symbols, next) {
					continue
				}
				ticker.Stop()
				cancel()
				<-done
				symbols = next
				logger.Info("restarting ingestion with updated market symbols", "symbols", symbols)
				restart = true
			}
		}
	}
}
