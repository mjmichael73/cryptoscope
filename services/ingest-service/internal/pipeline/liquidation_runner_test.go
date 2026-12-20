package pipeline

import (
	"context"
	"sync"
	"testing"
	"time"

	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/domain"
	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/source"
)

type fakeLiquidationStream struct {
	name string
	run  func(ctx context.Context, symbols []string, sink source.LiquidationSink) error
}

func (f *fakeLiquidationStream) Name() string { return f.name }

func (f *fakeLiquidationStream) Run(
	ctx context.Context, symbols []string, sink source.LiquidationSink,
) error {
	if f.run != nil {
		return f.run(ctx, symbols, sink)
	}
	<-ctx.Done()
	return ctx.Err()
}

type fakeLiquidationPublisher struct {
	mu        sync.Mutex
	published []domain.Liquidation
	keys      []string
	err       error
}

func (f *fakeLiquidationPublisher) Publish(_ context.Context, key string, value any) error {
	if f.err != nil {
		return f.err
	}
	f.mu.Lock()
	defer f.mu.Unlock()
	f.keys = append(f.keys, key)
	f.published = append(f.published, value.(domain.Liquidation))
	return nil
}

func (f *fakeLiquidationPublisher) rows() []domain.Liquidation {
	f.mu.Lock()
	defer f.mu.Unlock()
	return append([]domain.Liquidation{}, f.published...)
}

func validLiquidation() domain.Liquidation {
	return domain.Liquidation{
		Symbol:   "BTCUSDT",
		Source:   "binance",
		Side:     "long",
		Price:    100,
		Size:     2,
		TsMillis: 1_700_000_000_000,
	}
}

func TestLiquidationRunnerPublishesValidRecords(t *testing.T) {
	pub := &fakeLiquidationPublisher{}
	stream := &fakeLiquidationStream{
		name: "binance",
		run: func(ctx context.Context, _ []string, sink source.LiquidationSink) error {
			sink(validLiquidation())
			invalid := validLiquidation()
			invalid.Side = "sideways"
			sink(invalid)
			<-ctx.Done()
			return ctx.Err()
		},
	}

	ctx, cancel := context.WithCancel(context.Background())
	runner := NewLiquidationRunner(
		[]source.LiquidationStream{stream}, []string{"BTCUSDT"}, pub, testLogger(),
	)
	done := make(chan error, 1)
	go func() { done <- runner.Run(ctx) }()

	deadline := time.After(3 * time.Second)
	for len(pub.rows()) == 0 {
		select {
		case <-deadline:
			cancel()
			t.Fatal("timed out waiting for a liquidation")
		case <-time.After(10 * time.Millisecond):
		}
	}
	cancel()
	if err := <-done; err != context.Canceled {
		t.Fatalf("expected the cancelled context, got %v", err)
	}

	rows := pub.rows()
	if len(rows) != 1 {
		t.Fatalf("expected only the valid liquidation to be published, got %+v", rows)
	}
	if pub.keys[0] != "BTCUSDT" {
		t.Fatalf("expected the symbol as the partition key, got %q", pub.keys[0])
	}
}

func TestLiquidationRunnerKeepsRunningWhenPublishFails(t *testing.T) {
	pub := &fakeLiquidationPublisher{err: context.DeadlineExceeded}
	stream := &fakeLiquidationStream{
		name: "binance",
		run: func(ctx context.Context, _ []string, sink source.LiquidationSink) error {
			sink(validLiquidation())
			<-ctx.Done()
			return ctx.Err()
		},
	}

	ctx, cancel := context.WithCancel(context.Background())
	runner := NewLiquidationRunner(
		[]source.LiquidationStream{stream}, []string{"BTCUSDT"}, pub, testLogger(),
	)
	done := make(chan error, 1)
	go func() { done <- runner.Run(ctx) }()

	time.Sleep(50 * time.Millisecond)
	cancel()
	if err := <-done; err != context.Canceled {
		t.Fatalf("expected the cancelled context, got %v", err)
	}
}
