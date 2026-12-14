package pipeline

import (
	"context"
	"sync"
	"testing"
	"time"

	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/domain"
	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/source"
)

type fakeDepthStream struct {
	name string
	run  func(ctx context.Context, symbols []string, sink source.DepthSink) error
}

func (f *fakeDepthStream) Name() string { return f.name }

func (f *fakeDepthStream) Run(ctx context.Context, symbols []string, sink source.DepthSink) error {
	if f.run != nil {
		return f.run(ctx, symbols, sink)
	}
	<-ctx.Done()
	return ctx.Err()
}

type fakeDepthPublisher struct {
	mu        sync.Mutex
	published []domain.DepthSnapshot
	keys      []string
	err       error
}

func (f *fakeDepthPublisher) Publish(_ context.Context, key string, value any) error {
	if f.err != nil {
		return f.err
	}
	f.mu.Lock()
	defer f.mu.Unlock()
	f.keys = append(f.keys, key)
	f.published = append(f.published, value.(domain.DepthSnapshot))
	return nil
}

func (f *fakeDepthPublisher) snapshots() []domain.DepthSnapshot {
	f.mu.Lock()
	defer f.mu.Unlock()
	return append([]domain.DepthSnapshot{}, f.published...)
}

func validDepthSnapshot() domain.DepthSnapshot {
	return domain.DepthSnapshot{
		Symbol:   "BTCUSDT",
		Source:   "binance",
		TsMillis: 1_700_000_000_000,
		Bids:     []domain.DepthLevel{{Price: 100, Size: 2}},
		Asks:     []domain.DepthLevel{{Price: 101, Size: 1}},
	}
}

func TestDepthRunnerPublishesValidSnapshots(t *testing.T) {
	pub := &fakeDepthPublisher{}
	stream := &fakeDepthStream{name: "binance", run: func(ctx context.Context, _ []string, sink source.DepthSink) error {
		sink(validDepthSnapshot())
		invalid := validDepthSnapshot()
		invalid.Bids = nil
		sink(invalid)
		<-ctx.Done()
		return ctx.Err()
	}}

	ctx, cancel := context.WithCancel(context.Background())
	runner := NewDepthRunner([]source.DepthStream{stream}, []string{"BTCUSDT"}, pub, testLogger())
	done := make(chan error, 1)
	go func() { done <- runner.Run(ctx) }()

	deadline := time.After(3 * time.Second)
	for len(pub.snapshots()) == 0 {
		select {
		case <-deadline:
			cancel()
			t.Fatal("timed out waiting for a depth snapshot")
		case <-time.After(10 * time.Millisecond):
		}
	}
	cancel()
	if err := <-done; err != context.Canceled {
		t.Fatalf("expected the cancelled context, got %v", err)
	}

	snapshots := pub.snapshots()
	if len(snapshots) != 1 {
		t.Fatalf("expected only the valid snapshot to be published, got %+v", snapshots)
	}
	if pub.keys[0] != "BTCUSDT" {
		t.Fatalf("expected the symbol as the partition key, got %q", pub.keys[0])
	}
}

func TestDepthRunnerKeepsRunningWhenPublishFails(t *testing.T) {
	pub := &fakeDepthPublisher{err: context.DeadlineExceeded}
	stream := &fakeDepthStream{name: "binance", run: func(ctx context.Context, _ []string, sink source.DepthSink) error {
		sink(validDepthSnapshot())
		<-ctx.Done()
		return ctx.Err()
	}}

	ctx, cancel := context.WithCancel(context.Background())
	runner := NewDepthRunner([]source.DepthStream{stream}, []string{"BTCUSDT"}, pub, testLogger())
	done := make(chan error, 1)
	go func() { done <- runner.Run(ctx) }()

	time.Sleep(50 * time.Millisecond)
	cancel()
	if err := <-done; err != context.Canceled {
		t.Fatalf("expected the cancelled context, got %v", err)
	}
}
