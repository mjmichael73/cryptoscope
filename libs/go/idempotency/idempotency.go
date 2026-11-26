// Package idempotency implements deduplication and idempotency-key storage on
// top of Redis.
//
// Our ingestion and command paths are at-least-once, so retries and
// redeliveries are normal. This package turns a key into a cheap "have I
// already handled this" check.
package idempotency

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"fmt"
	"time"

	"github.com/redis/go-redis/v9"
)

// claimTTL bounds how long a reservation can stay in flight before another
// worker may claim it. Publishing a tick takes milliseconds; the window only
// has to outlive a slow producer, not the retention time of a completed key.
// It also means a worker that crashes mid-publish cannot block retries forever.
const claimTTL = 30 * time.Second

// completedValue marks a key whose work finished successfully.
const completedValue = "done"

// confirmScript marks a reservation as completed only while the given token
// still owns it, keeping the key for the store's configured TTL.
var confirmScript = redis.NewScript(`
if redis.call("GET", KEYS[1]) == ARGV[1] then
  redis.call("SET", KEYS[1], ARGV[2], "PX", ARGV[3])
  return 1
end
return 0
`)

// releaseScript drops a reservation only while the given token owns it, so a
// stale worker cannot delete a newer worker's reservation.
var releaseScript = redis.NewScript(`
if redis.call("GET", KEYS[1]) == ARGV[1] then
  redis.call("DEL", KEYS[1])
  return 1
end
return 0
`)

// Store records keys that have already been processed.
type Store struct {
	client *redis.Client
	ttl    time.Duration
	prefix string
}

// NewStore builds a Store backed by the given Redis client. Entries expire
// after ttl so the key space does not grow without bound.
func NewStore(client *redis.Client, prefix string, ttl time.Duration) *Store {
	return &Store{client: client, ttl: ttl, prefix: prefix}
}

// Claim reserves key for the caller until it calls Confirm or Release. It
// returns ok=false when the key is already reserved by another worker or has
// already completed, in which case the caller should skip the work. The token
// identifies this reservation and must be passed back to Confirm or Release.
//
// The reservation expires after a short TTL so an abandoned in-flight key does
// not suppress retries indefinitely.
func (s *Store) Claim(ctx context.Context, key string) (string, bool, error) {
	token, err := newClaimToken()
	if err != nil {
		return "", false, err
	}
	ok, err := s.client.SetNX(ctx, s.entryKey(key), token, claimTTL).Result()
	if err != nil {
		return "", false, err
	}
	if !ok {
		return "", false, nil
	}
	return token, true, nil
}

// Confirm records that the work reserved by token finished successfully, so
// future calls to Claim skip the key for the store's configured TTL. If the
// reservation is no longer held by token (for example because it expired), the
// key is left untouched; the work itself still succeeded.
func (s *Store) Confirm(ctx context.Context, key, token string) error {
	return confirmScript.Run(ctx, s.client,
		[]string{s.entryKey(key)},
		token, completedValue, s.ttl.Milliseconds(),
	).Err()
}

// Release abandons the reservation held by token so the key can be claimed
// again, for example after the downstream publish failed. A reservation owned
// by another token is left untouched.
func (s *Store) Release(ctx context.Context, key, token string) error {
	return releaseScript.Run(ctx, s.client,
		[]string{s.entryKey(key)},
		token,
	).Err()
}

// Remember stores a serialized result for an idempotency key so a replay of the
// same command can return the original outcome.
func (s *Store) Remember(ctx context.Context, key, value string) error {
	return s.client.Set(ctx, s.resultKey(key), value, s.ttl).Err()
}

// Recall returns a previously stored result and whether one existed.
func (s *Store) Recall(ctx context.Context, key string) (string, bool, error) {
	val, err := s.client.Get(ctx, s.resultKey(key)).Result()
	if err == redis.Nil {
		return "", false, nil
	}
	if err != nil {
		return "", false, err
	}
	return val, true, nil
}

func (s *Store) entryKey(key string) string {
	return s.prefix + ":" + key
}

func (s *Store) resultKey(key string) string {
	return s.prefix + ":result:" + key
}

func newClaimToken() (string, error) {
	var b [16]byte
	if _, err := rand.Read(b[:]); err != nil {
		return "", fmt.Errorf("generate dedupe claim token: %w", err)
	}
	return hex.EncodeToString(b[:]), nil
}
