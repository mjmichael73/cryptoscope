package e2e

import (
	"context"
	"encoding/json"
	"testing"

	"github.com/mojimich2015/cryptoscope/services/stream-processor/internal/domain"
)

func TestE2E_LargePrintsAreArchivedAndStored(t *testing.T) {
	p := newPipeline([]string{"1m"})
	raw, err := json.Marshal(domain.Tick{
		Symbol:     "BTCUSDT",
		Price:      50_000,
		Volume:     3,
		TradeCount: 1,
		Source:     "binance",
		TsMillis:   1_000,
		LargePrints: []domain.LargePrint{
			{TsMillis: 1_000, Price: 50_000, Size: 3, Buy: true, Notional: 150_000},
		},
	})
	if err != nil {
		t.Fatalf("marshal: %v", err)
	}

	if err := p.processor.Handle(context.Background(), domain.Message{
		Topic: "market.ticks.raw",
		Value: raw,
	}); err != nil {
		t.Fatalf("handle: %v", err)
	}

	if len(p.prints.prints) != 1 {
		t.Fatalf("expected one stored print, got %+v", p.prints.prints)
	}
	if p.prints.prints[0].TsMillis != 1_000 || !p.prints.prints[0].Buy {
		t.Fatalf("print lost its trade identity: %+v", p.prints.prints[0])
	}
	if len(p.archive.ticks) != 1 || len(p.archive.ticks[0].LargePrints) != 1 {
		t.Fatalf("expected the archive to keep the print, got %+v", p.archive.ticks)
	}
}
