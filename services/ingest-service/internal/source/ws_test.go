package source

import (
	"context"
	"errors"
	"log/slog"
	"sync/atomic"
	"testing"
	"time"
)

func TestRunReconnectLoopRetriesUntilCancelled(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()

	var consumed, flushed atomic.Int32
	go func() {
		for consumed.Load() < 3 {
			time.Sleep(time.Millisecond)
		}
		cancel()
	}()

	err := runReconnectLoop(
		ctx,
		slog.Default(),
		"test stream disconnected, reconnecting",
		nil,
		time.Millisecond,
		2*time.Millisecond,
		func(context.Context) error {
			consumed.Add(1)
			return errors.New("connection refused")
		},
		func(context.Context) { flushed.Add(1) },
	)

	if !errors.Is(err, context.Canceled) {
		t.Fatalf("expected context.Canceled, got %v", err)
	}
	if consumed.Load() < 3 {
		t.Fatalf("expected the loop to retry, consumed %d times", consumed.Load())
	}
	if flushed.Load() < 3 {
		t.Fatalf("expected cursors to flush after every attempt, flushed %d times", flushed.Load())
	}
}

func TestRunReconnectLoopStopsWhenContextAlreadyDone(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	cancel()

	err := runReconnectLoop(
		ctx,
		slog.Default(),
		"test stream disconnected, reconnecting",
		nil,
		time.Millisecond,
		time.Millisecond,
		func(context.Context) error {
			t.Fatal("consume must not run on a cancelled context")
			return nil
		},
		func(context.Context) {},
	)

	if !errors.Is(err, context.Canceled) {
		t.Fatalf("expected context.Canceled, got %v", err)
	}
}
