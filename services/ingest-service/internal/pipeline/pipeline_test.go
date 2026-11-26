package pipeline

import (
	"context"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"testing"

	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/domain"
)

type fakeDeduper struct {
	seen    map[string]bool
	claimed map[string]string
	seq     int
	err     error
}

func (f *fakeDeduper) Claim(_ context.Context, key string) (string, bool, error) {
	if f.err != nil {
		return "", false, f.err
	}
	if f.seen[key] {
		return "", false, nil
	}
	if f.claimed == nil {
		f.claimed = map[string]string{}
	}
	if _, ok := f.claimed[key]; ok {
		return "", false, nil
	}
	f.seq++
	token := fmt.Sprintf("token-%d", f.seq)
	f.claimed[key] = token
	return token, true, nil
}

func (f *fakeDeduper) Confirm(_ context.Context, key, token string) error {
	if f.claimed[key] != token {
		return nil
	}
	f.seen[key] = true
	delete(f.claimed, key)
	return nil
}

func (f *fakeDeduper) Release(_ context.Context, key, token string) error {
	if f.claimed[key] == token {
		delete(f.claimed, key)
	}
	return nil
}

type fakePublisher struct {
	published []domain.Tick
	err       error
}

func (f *fakePublisher) Publish(_ context.Context, _ string, value any) error {
	if f.err != nil {
		return f.err
	}
	f.published = append(f.published, value.(domain.Tick))
	return nil
}

func testLogger() *slog.Logger {
	return slog.New(slog.NewTextHandler(io.Discard, nil))
}

func TestProcessPublishesValidTicksOnce(t *testing.T) {
	deduper := &fakeDeduper{seen: map[string]bool{}}
	publisher := &fakePublisher{}
	p := New(deduper, publisher, testLogger())

	tick := domain.Tick{Symbol: "BTCUSDT", Price: 1, Source: "binance", TsMillis: 1_700_000_000_000}
	batch := []domain.Tick{tick, tick} // the second is a duplicate

	result, err := p.Process(context.Background(), batch)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if result.Published != 1 || result.Skipped != 1 {
		t.Fatalf("expected 1 published and 1 skipped, got %+v", result)
	}
	if len(publisher.published) != 1 {
		t.Fatalf("expected 1 message published, got %d", len(publisher.published))
	}
}

func TestProcessCountsInvalidTicks(t *testing.T) {
	p := New(&fakeDeduper{seen: map[string]bool{}}, &fakePublisher{}, testLogger())
	batch := []domain.Tick{{Symbol: "", Price: 0}}
	result, err := p.Process(context.Background(), batch)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if result.Invalid != 1 || result.Published != 0 {
		t.Fatalf("expected 1 invalid and 0 published, got %+v", result)
	}
}

func TestProcessReturnsPublishError(t *testing.T) {
	publisher := &fakePublisher{err: errors.New("broker down")}
	p := New(&fakeDeduper{seen: map[string]bool{}}, publisher, testLogger())
	tick := domain.Tick{Symbol: "BTCUSDT", Price: 1, Source: "binance", TsMillis: 1}
	if _, err := p.Process(context.Background(), []domain.Tick{tick}); err == nil {
		t.Fatal("expected the publish error to propagate")
	}
}

func TestProcessPublishFailureDoesNotSuppressRetry(t *testing.T) {
	publisher := &fakePublisher{err: errors.New("broker down")}
	deduper := &fakeDeduper{seen: map[string]bool{}}
	p := New(deduper, publisher, testLogger())
	tick := domain.Tick{Symbol: "BTCUSDT", Price: 1, Source: "binance", TsMillis: 1_700_000_000_000}
	batch := []domain.Tick{tick}

	if _, err := p.Process(context.Background(), batch); err == nil {
		t.Fatal("expected the publish error to propagate")
	}

	// The broker recovers and the scheduler polls the same tick again. It was
	// never published, so it must not be skipped as a duplicate.
	publisher.err = nil
	result, err := p.Process(context.Background(), batch)
	if err != nil {
		t.Fatalf("unexpected error on retry: %v", err)
	}
	if result.Published != 1 || result.Skipped != 0 {
		t.Fatalf("expected the retried tick to be published, got %+v", result)
	}
	if len(publisher.published) != 1 {
		t.Fatalf("expected 1 message published after retry, got %d", len(publisher.published))
	}

	// Once the retry succeeds the tick is completed, so a later poll still
	// skips it.
	result, err = p.Process(context.Background(), batch)
	if err != nil {
		t.Fatalf("unexpected error after successful publish: %v", err)
	}
	if result.Published != 0 || result.Skipped != 1 {
		t.Fatalf("expected the published tick to be skipped, got %+v", result)
	}
}

func TestProcessPublishFailureReleasesReservation(t *testing.T) {
	publisher := &fakePublisher{err: errors.New("broker down")}
	deduper := &fakeDeduper{seen: map[string]bool{}}
	p := New(deduper, publisher, testLogger())
	tick := domain.Tick{Symbol: "BTCUSDT", Price: 1, Source: "binance", TsMillis: 1}

	if _, err := p.Process(context.Background(), []domain.Tick{tick}); err == nil {
		t.Fatal("expected the publish error to propagate")
	}
	if len(deduper.claimed) != 0 {
		t.Fatalf("expected the failed claim to be released, still held: %v", deduper.claimed)
	}
	if deduper.seen[tick.DedupeKey()] {
		t.Fatal("expected an unpublished tick not to be marked as seen")
	}
}
