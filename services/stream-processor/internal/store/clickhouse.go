package store

import (
	"context"
	"fmt"

	"github.com/ClickHouse/clickhouse-go/v2"
	"github.com/ClickHouse/clickhouse-go/v2/lib/driver"

	"github.com/mojimich2015/cryptoscope/services/stream-processor/internal/domain"
)

// ClickHouseCandles persists candles to ClickHouse.
//
// The target table uses a ReplacingMergeTree so a re-inserted candle for the
// same key replaces the old row on merge, which gives us idempotent writes.
type ClickHouseCandles struct {
	conn driver.Conn
}

// NewClickHouseCandles opens a connection to ClickHouse.
func NewClickHouseCandles(ctx context.Context, addr, database, user, password string) (*ClickHouseCandles, error) {
	conn, err := clickhouse.Open(&clickhouse.Options{
		Addr: []string{addr},
		Auth: clickhouse.Auth{
			Database: database,
			Username: user,
			Password: password,
		},
	})
	if err != nil {
		return nil, err
	}
	if err := conn.Ping(ctx); err != nil {
		return nil, fmt.Errorf("clickhouse ping: %w", err)
	}
	if err := ensureCandlesTable(ctx, conn); err != nil {
		return nil, fmt.Errorf("ensure candles table: %w", err)
	}
	if err := ensureLargePrintsTable(ctx, conn); err != nil {
		return nil, fmt.Errorf("ensure large_prints table: %w", err)
	}
	if err := ensureOrderBookTable(ctx, conn); err != nil {
		return nil, fmt.Errorf("ensure order_book_snapshots table: %w", err)
	}
	if err := ensureLiquidationsTable(ctx, conn); err != nil {
		return nil, fmt.Errorf("ensure liquidations table: %w", err)
	}
	return &ClickHouseCandles{conn: conn}, nil
}

func ensureCandlesTable(ctx context.Context, conn driver.Conn) error {
	if err := conn.Exec(ctx, `
		CREATE TABLE IF NOT EXISTS candles (
			tenant_id   String,
			symbol      String,
			interval    String,
			open_time   Int64,
			open        Float64,
			high        Float64,
			low         Float64,
			close       Float64,
			volume      Float64,
			buy_volume  Float64,
			trade_count Int32
		) ENGINE = ReplacingMergeTree()
		ORDER BY (tenant_id, symbol, interval, open_time)
	`); err != nil {
		return err
	}
	// Existing installations created the table before taker-buy volume was
	// tracked, so add the column in place instead of requiring a rebuild.
	return conn.Exec(ctx, `
		ALTER TABLE candles ADD COLUMN IF NOT EXISTS buy_volume Float64 DEFAULT 0
	`)
}

// ensureLargePrintsTable creates the per-print table. The ORDER BY key holds
// the print's identity, so a redelivered tick converges instead of duplicating
// a marker when the parts merge.
func ensureLargePrintsTable(ctx context.Context, conn driver.Conn) error {
	return conn.Exec(ctx, `
		CREATE TABLE IF NOT EXISTS large_prints (
			tenant_id String,
			symbol    String,
			ts_millis Int64,
			price     Float64,
			size      Float64,
			buy       Bool,
			notional  Float64
		) ENGINE = ReplacingMergeTree()
		ORDER BY (tenant_id, symbol, ts_millis, price, size, buy)
	`)
}

// SaveLargePrints writes the prints carried by one tick.
func (c *ClickHouseCandles) SaveLargePrints(ctx context.Context, tenantID, symbol string, prints []domain.LargePrint) error {
	if len(prints) == 0 {
		return nil
	}
	batch, err := c.conn.PrepareBatch(ctx, `
		INSERT INTO large_prints (tenant_id, symbol, ts_millis, price, size, buy, notional)`)
	if err != nil {
		return err
	}
	for _, print := range prints {
		if err := batch.Append(
			tenantID,
			symbol,
			print.TsMillis,
			print.Price,
			print.Size,
			print.Buy,
			print.Notional,
		); err != nil {
			return err
		}
	}
	return batch.Send()
}

// ensureOrderBookTable creates the depth snapshot table. One row holds the
// whole top-N book as parallel price/size arrays, which keeps a snapshot
// atomic and cheap to read back for a heatmap.
func ensureOrderBookTable(ctx context.Context, conn driver.Conn) error {
	return conn.Exec(ctx, `
		CREATE TABLE IF NOT EXISTS order_book_snapshots (
			tenant_id  String,
			symbol     String,
			source     String,
			ts_millis  Int64,
			bid_prices Array(Float64),
			bid_sizes  Array(Float64),
			ask_prices Array(Float64),
			ask_sizes  Array(Float64)
		) ENGINE = ReplacingMergeTree()
		ORDER BY (tenant_id, symbol, source, ts_millis)
	`)
}

// SaveDepthSnapshot writes one complete book observation.
func (c *ClickHouseCandles) SaveDepthSnapshot(ctx context.Context, tenantID string, snapshot domain.DepthSnapshot) error {
	bidPrices := make([]float64, len(snapshot.Bids))
	bidSizes := make([]float64, len(snapshot.Bids))
	for i, level := range snapshot.Bids {
		bidPrices[i] = level.Price
		bidSizes[i] = level.Size
	}
	askPrices := make([]float64, len(snapshot.Asks))
	askSizes := make([]float64, len(snapshot.Asks))
	for i, level := range snapshot.Asks {
		askPrices[i] = level.Price
		askSizes[i] = level.Size
	}
	return c.conn.Exec(ctx, `
		INSERT INTO order_book_snapshots (
			tenant_id, symbol, source, ts_millis, bid_prices, bid_sizes, ask_prices, ask_sizes
		) VALUES (?, ?, ?, ?, ?, ?, ?, ?)`,
		tenantID,
		snapshot.Symbol,
		snapshot.Source,
		snapshot.TsMillis,
		bidPrices,
		bidSizes,
		askPrices,
		askSizes,
	)
}

// ensureLiquidationsTable creates the forced-order table. The ORDER BY key
// holds a record's identity, so a redelivered message converges on merge.
func ensureLiquidationsTable(ctx context.Context, conn driver.Conn) error {
	return conn.Exec(ctx, `
		CREATE TABLE IF NOT EXISTS liquidations (
			tenant_id String,
			symbol    String,
			source    String,
			side      String,
			price     Float64,
			size      Float64,
			ts_millis Int64
		) ENGINE = ReplacingMergeTree()
		ORDER BY (tenant_id, symbol, ts_millis, side, price, size)
	`)
}

// SaveLiquidation writes one forced order.
func (c *ClickHouseCandles) SaveLiquidation(ctx context.Context, tenantID string, liquidation domain.Liquidation) error {
	return c.conn.Exec(ctx, `
		INSERT INTO liquidations (
			tenant_id, symbol, source, side, price, size, ts_millis
		) VALUES (?, ?, ?, ?, ?, ?, ?)`,
		tenantID,
		liquidation.Symbol,
		liquidation.Source,
		liquidation.Side,
		liquidation.Price,
		liquidation.Size,
		liquidation.TsMillis,
	)
}

// SaveCandles writes a batch of candles. The batch API keeps the write
// efficient even under a heavy tick load.
func (c *ClickHouseCandles) SaveCandles(ctx context.Context, tenantID string, candles []domain.Candle) error {
	batch, err := c.conn.PrepareBatch(ctx, `
		INSERT INTO candles (
			tenant_id, symbol, interval, open_time, open, high, low, close, volume,
			buy_volume, trade_count
		)`)
	if err != nil {
		return err
	}
	for _, candle := range candles {
		err = batch.Append(
			tenantID,
			candle.Symbol,
			candle.Interval,
			candle.OpenTimeMs,
			candle.Open,
			candle.High,
			candle.Low,
			candle.Close,
			candle.Volume,
			candle.BuyVolume,
			candle.TradeCount,
		)
		if err != nil {
			return err
		}
	}
	return batch.Send()
}
