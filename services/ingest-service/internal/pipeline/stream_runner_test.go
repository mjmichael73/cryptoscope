package pipeline

import (
	"context"
	"math"
	"testing"
	"time"

	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/source"
)

type fakeTradeStream struct {
	name string
	run  func(ctx context.Context, symbols []string, sink source.TradeSink) error
}

func (f *fakeTradeStream) Name() string { return f.name }

func (f *fakeTradeStream) Run(ctx context.Context, symbols []string, sink source.TradeSink) error {
	if f.run != nil {
		return f.run(ctx, symbols, sink)
	}
	<-ctx.Done()
	return ctx.Err()
}

func newRunner(streams []TradeStream, flush time.Duration, pub *fakePublisher) *StreamRunner {
	deduper := &fakeDeduper{seen: map[string]bool{}}
	return NewStreamRunner(streams, []string{"BTCUSDT"}, flush, New(deduper, pub, testLogger()), testLogger())
}

type fakeTickMetrics struct {
	ticks [][2]string
}

func (f *fakeTickMetrics) RecordStreamTick(source, symbol string) {
	f.ticks = append(f.ticks, [2]string{source, symbol})
}

func TestStreamRunnerRecordsPublishedTicksAsCoverage(t *testing.T) {
	pub := &fakePublisher{}
	metrics := &fakeTickMetrics{}
	stream := &fakeTradeStream{name: "binance", run: func(ctx context.Context, _ []string, sink source.TradeSink) error {
		sink(source.Trade{Symbol: "BTCUSDT", Source: "binance", Price: 100, Size: 0.5, Buy: true, TsMillis: 1_700_000_000_100})
		<-ctx.Done()
		return ctx.Err()
	}}

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	runner := newRunner([]TradeStream{stream}, time.Second, pub)
	runner.SetTickMetrics(metrics)
	done := make(chan error, 1)
	go func() { done <- runner.Run(ctx) }()

	deadline := time.After(3 * time.Second)
	for len(metrics.ticks) == 0 {
		select {
		case <-deadline:
			t.Fatal("timed out waiting for the first recorded tick")
		case <-time.After(10 * time.Millisecond):
		}
	}
	cancel()
	<-done

	if metrics.ticks[0] != [2]string{"binance", "BTCUSDT"} {
		t.Fatalf("expected a binance BTCUSDT coverage tick, got %+v", metrics.ticks)
	}
}

func TestStreamRunnerPublishesACompletedSecond(t *testing.T) {
	pub := &fakePublisher{}
	stream := &fakeTradeStream{name: "binance", run: func(ctx context.Context, _ []string, sink source.TradeSink) error {
		sink(source.Trade{Symbol: "BTCUSDT", Source: "binance", Price: 100, Size: 0.5, Buy: true, TsMillis: 1_700_000_000_100})
		sink(source.Trade{Symbol: "BTCUSDT", Source: "binance", Price: 101, Size: 0.25, Buy: false, TsMillis: 1_700_000_000_200})
		<-ctx.Done()
		return ctx.Err()
	}}

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	done := make(chan error, 1)
	go func() { done <- newRunner([]TradeStream{stream}, time.Second, pub).Run(ctx) }()

	deadline := time.After(3 * time.Second)
	for {
		if len(pub.published) > 0 {
			break
		}
		select {
		case <-deadline:
			t.Fatal("timed out waiting for the first flush")
		case <-time.After(10 * time.Millisecond):
		}
	}

	tick := pub.published[0]
	if tick.Symbol != "BTCUSDT" || tick.Volume != 0.75 || tick.BuyVolume != 0.5 || tick.TradeCount != 2 {
		t.Fatalf("expected one folded tick, got %+v", tick)
	}

	cancel()
	select {
	case <-done:
	case <-time.After(3 * time.Second):
		t.Fatal("runner did not stop after cancellation")
	}
}

func TestStreamRunnerDrainsTheOpenSecondOnShutdown(t *testing.T) {
	pub := &fakePublisher{}
	stream := &fakeTradeStream{name: "coinbase", run: func(ctx context.Context, _ []string, sink source.TradeSink) error {
		sink(source.Trade{
			Symbol:   "BTCUSD",
			Source:   "coinbase",
			Price:    50000,
			Size:     0.4,
			Buy:      true,
			TsMillis: time.Now().UnixMilli(),
		})
		<-ctx.Done()
		return ctx.Err()
	}}

	ctx, cancel := context.WithCancel(context.Background())
	// A very long flush interval guarantees the tick can only come from the
	// shutdown drain, not the ticker.
	runner := newRunner([]TradeStream{stream}, time.Hour, pub)
	done := make(chan error, 1)
	go func() { done <- runner.Run(ctx) }()

	// Give the stream a moment to emit into the batcher.
	time.Sleep(50 * time.Millisecond)
	cancel()

	select {
	case <-done:
	case <-time.After(3 * time.Second):
		t.Fatal("runner did not stop after cancellation")
	}
	if len(pub.published) != 1 {
		t.Fatalf("expected the open second to be drained, got %+v", pub.published)
	}
	if math.Abs(pub.published[0].Volume-0.4) > 1e-9 {
		t.Fatalf("unexpected drained tick %+v", pub.published[0])
	}
}

func TestNewStreamRunnerRaisesASubSecondFlush(t *testing.T) {
	runner := newRunner(nil, 100*time.Millisecond, &fakePublisher{})
	if runner.flush != time.Second {
		t.Fatalf("expected the flush interval to be raised to 1s, got %v", runner.flush)
	}
}
