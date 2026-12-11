package store

import (
	"context"
	"fmt"
	"os"
	"testing"
	"time"

	"go.mongodb.org/mongo-driver/bson"

	"github.com/mojimich2015/cryptoscope/services/stream-processor/internal/domain"
)

// uniqueID namespaces a test's rows so repeated runs against the same
// ClickHouse/Mongo instance never see each other's data.
func uniqueID(prefix string) string {
	return fmt.Sprintf("%s-%d", prefix, time.Now().UnixNano())
}

func newClickHouseStore(t *testing.T) (*ClickHouseCandles, context.Context) {
	t.Helper()
	addr := os.Getenv("CLICKHOUSE_ADDR")
	if addr == "" {
		t.Skip("CLICKHOUSE_ADDR is not set; run through make test-processor")
	}
	ctx := context.Background()
	ch, err := NewClickHouseCandles(
		ctx, addr, os.Getenv("CLICKHOUSE_DB"), os.Getenv("CLICKHOUSE_USER"), os.Getenv("CLICKHOUSE_PASSWORD"),
	)
	if err != nil {
		t.Fatal(err)
	}
	return ch, ctx
}

func TestClickHouseCandlesRoundTrip(t *testing.T) {
	ch, ctx := newClickHouseStore(t)
	tenant := uniqueID("tenant")
	candle := domain.Candle{
		Symbol: "TESTUSDT", Interval: "1m", OpenTimeMs: 1_700_000_000_000,
		Open: 1, High: 2, Low: 0.5, Close: 1.5, Volume: 10, BuyVolume: 6, TradeCount: 3,
	}

	if err := ch.SaveCandles(ctx, tenant, []domain.Candle{candle}); err != nil {
		t.Fatal(err)
	}

	read := func() domain.Candle {
		t.Helper()
		var got domain.Candle
		var tradeCount int32
		row := ch.conn.QueryRow(ctx, `
			SELECT open, high, low, close, volume, buy_volume, trade_count
			FROM candles FINAL
			WHERE tenant_id = ? AND symbol = ? AND interval = ? AND open_time = ?`,
			tenant, candle.Symbol, candle.Interval, candle.OpenTimeMs)
		if err := row.Scan(&got.Open, &got.High, &got.Low, &got.Close, &got.Volume, &got.BuyVolume, &tradeCount); err != nil {
			t.Fatal(err)
		}
		got.TradeCount = int64(tradeCount)
		return got
	}

	got := read()
	if got.Open != candle.Open || got.High != candle.High || got.Low != candle.Low || got.Close != candle.Close ||
		got.Volume != candle.Volume || got.BuyVolume != candle.BuyVolume || got.TradeCount != candle.TradeCount {
		t.Fatalf("round trip mismatch: got %+v, want %+v", got, candle)
	}

	// A redelivered candle converges on the latest write instead of duplicating.
	candle.Close = 1.75
	if err := ch.SaveCandles(ctx, tenant, []domain.Candle{candle}); err != nil {
		t.Fatal(err)
	}
	if got := read(); got.Close != 1.75 {
		t.Fatalf("expected the replacement close 1.75, got %v", got.Close)
	}
}

func TestClickHouseLargePrintsRoundTrip(t *testing.T) {
	ch, ctx := newClickHouseStore(t)
	tenant := uniqueID("tenant")
	prints := []domain.LargePrint{
		{TsMillis: 1_700_000_000_000, Price: 2, Size: 3, Buy: true, Notional: 6},
		{TsMillis: 1_700_000_000_001, Price: 4, Size: 5, Buy: false, Notional: 20},
	}

	if err := ch.SaveLargePrints(ctx, tenant, "TESTUSDT", prints); err != nil {
		t.Fatal(err)
	}
	// A redelivered tick writes the same prints again; the identity key in
	// ORDER BY must converge them on merge.
	if err := ch.SaveLargePrints(ctx, tenant, "TESTUSDT", prints); err != nil {
		t.Fatal(err)
	}

	var count uint64
	if err := ch.conn.QueryRow(ctx, `SELECT count() FROM large_prints FINAL WHERE tenant_id = ?`, tenant).Scan(&count); err != nil {
		t.Fatal(err)
	}
	if count != 2 {
		t.Fatalf("expected the redelivered prints to converge to 2 rows, got %d", count)
	}

	var price, size, notional float64
	var buy bool
	if err := ch.conn.QueryRow(ctx, `
		SELECT price, size, buy, notional FROM large_prints FINAL
		WHERE tenant_id = ? AND ts_millis = ?`, tenant, prints[0].TsMillis,
	).Scan(&price, &size, &buy, &notional); err != nil {
		t.Fatal(err)
	}
	if price != prints[0].Price || size != prints[0].Size || buy != prints[0].Buy || notional != prints[0].Notional {
		t.Fatalf("stored print lost fields: price=%v size=%v buy=%v notional=%v", price, size, buy, notional)
	}

	// An empty batch is a no-op, not an empty insert.
	if err := ch.SaveLargePrints(ctx, tenant, "TESTUSDT", nil); err != nil {
		t.Fatalf("empty batch should be a no-op, got %v", err)
	}
}

func newMongoArchive(t *testing.T) (*MongoArchive, context.Context) {
	t.Helper()
	uri := os.Getenv("MONGO_URI")
	if uri == "" {
		t.Skip("MONGO_URI is not set; run through make test-processor")
	}
	ctx := context.Background()
	archive, err := NewMongoArchive(ctx, uri, os.Getenv("MONGO_DB"))
	if err != nil {
		t.Fatal(err)
	}
	return archive, ctx
}

func TestMongoArchiveSavesTick(t *testing.T) {
	archive, ctx := newMongoArchive(t)
	tenant := uniqueID("tenant")
	tick := domain.Tick{
		Symbol: "TESTUSDT", Price: 100, Volume: 2, BuyVolume: 1, TradeCount: 3,
		Source: "test", TsMillis: 1_700_000_000_000,
		LargePrints: []domain.LargePrint{{TsMillis: 1, Price: 100, Size: 2, Buy: true, Notional: 200}},
	}

	if err := archive.SaveTick(ctx, tenant, tick); err != nil {
		t.Fatal(err)
	}

	var doc rawTickDoc
	if err := archive.collection.FindOne(ctx, bson.M{"tenant_id": tenant}).Decode(&doc); err != nil {
		t.Fatal(err)
	}
	if doc.Symbol != tick.Symbol || doc.Price != tick.Price || doc.Volume != tick.Volume || doc.TradeCount != tick.TradeCount {
		t.Fatalf("stored document lost fields: %+v", doc)
	}
	if len(doc.LargePrints) != 1 || doc.LargePrints[0].Size != 2 || !doc.LargePrints[0].Buy {
		t.Fatalf("stored document lost its large prints: %+v", doc.LargePrints)
	}
	if doc.StoredAt.IsZero() {
		t.Fatal("expected the archive timestamp to be set")
	}
}
