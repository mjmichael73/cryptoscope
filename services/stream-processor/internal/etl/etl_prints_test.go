package etl

import (
	"context"
	"errors"
	"testing"

	"github.com/mojimich2015/cryptoscope/services/stream-processor/internal/domain"
)

func TestHandleSavesLargePrints(t *testing.T) {
	archive := &fakeArchive{}
	prints := &fakePrints{}
	proc := newProcessorWithPrints(archive, &fakeCandles{}, &fakePublisher{}, &fakeDeadLetters{}, prints)

	tick := domain.Tick{
		Symbol:   "BTCUSDT",
		Price:    50_000,
		Volume:   3,
		TsMillis: 1_000,
		LargePrints: []domain.LargePrint{
			{TsMillis: 1_000, Price: 50_000, Size: 3, Buy: true, Notional: 150_000},
		},
	}
	if err := proc.Handle(context.Background(), payload(t, tick)); err != nil {
		t.Fatalf("handle: %v", err)
	}
	if len(prints.saved) != 1 {
		t.Fatalf("expected one saved print, got %+v", prints.saved)
	}
	if prints.saved[0].symbol != "BTCUSDT" || prints.saved[0].print.Notional != 150_000 {
		t.Fatalf("unexpected saved print: %+v", prints.saved[0])
	}
}

func TestHandleSkipsThePrintStoreWithoutPrints(t *testing.T) {
	prints := &fakePrints{}
	proc := newProcessorWithPrints(&fakeArchive{}, &fakeCandles{}, &fakePublisher{}, &fakeDeadLetters{}, prints)

	if err := proc.Handle(context.Background(), payload(t, domain.Tick{Symbol: "BTCUSDT", Price: 100, TsMillis: 0})); err != nil {
		t.Fatalf("handle: %v", err)
	}
	if len(prints.saved) != 0 {
		t.Fatalf("expected no print write, got %+v", prints.saved)
	}
}

func TestHandleReturnsErrorWhenPrintStoreFails(t *testing.T) {
	archive := &fakeArchive{}
	prints := &fakePrints{err: errors.New("clickhouse down")}
	proc := newProcessorWithPrints(archive, &fakeCandles{}, &fakePublisher{}, &fakeDeadLetters{}, prints)

	tick := domain.Tick{
		Symbol:      "BTCUSDT",
		Price:       50_000,
		Volume:      3,
		TsMillis:    1_000,
		LargePrints: []domain.LargePrint{{TsMillis: 1_000, Price: 50_000, Size: 3, Notional: 150_000}},
	}
	if err := proc.Handle(context.Background(), payload(t, tick)); err == nil {
		t.Fatal("expected an error so the tick stays uncommitted when a print write fails")
	}
	if len(archive.saved) != 1 {
		t.Fatalf("expected the tick to be archived before the print write, got %d", len(archive.saved))
	}
}
