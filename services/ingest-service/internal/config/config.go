// Package config loads the ingest service configuration from the environment.
package config

import (
	"fmt"
	"os"
	"strconv"
	"strings"
	"time"

	shared "github.com/mojimich2015/cryptoscope/libs/go/config"
)

// Config holds everything the ingest service needs to run.
type Config struct {
	LogLevel string

	KafkaBrokers []string
	TicksTopic   string
	// DepthTopic carries top-of-book snapshots when DepthEnabled is set.
	DepthTopic string
	// DepthEnabled turns on order-book depth capture alongside the trade
	// streams. It only applies in WebSocket mode.
	DepthEnabled bool
	// LiquidationsTopic carries forced orders from derivatives venues when
	// LiquidationsEnabled is set.
	LiquidationsTopic string
	// LiquidationsEnabled turns on forced-order capture alongside the trade
	// streams. It only applies in WebSocket mode.
	LiquidationsEnabled bool

	RedisAddr         string
	RedisPassword     string
	RedisPasswordFile bool
	RedisDB           int
	RedisTLS          bool

	BinanceBaseURL  string
	CoinbaseBaseURL string

	// WebSocket trade streams replace REST polling when enabled. The stream
	// URLs are separate from the REST base URLs because they use a different
	// scheme and path.
	WebSocketEnabled  bool
	BinanceStreamURL  string
	CoinbaseStreamURL string
	// BinanceFuturesStreamURL is the USD-M futures WebSocket base used for
	// forced orders; it is a different host from the spot stream.
	BinanceFuturesStreamURL string
	StreamFlush             time.Duration

	Symbols      []string
	PollInterval time.Duration

	// LargePrintNotional is the minimum notional (price times size, in the
	// quote currency) at which a single trade is forwarded on the tick as a
	// large-print marker. Zero disables collection.
	LargePrintNotional float64

	OTLPEndpoint  string
	OTLPNamespace string
	MetricsAddr   string
}

// Load reads the configuration, applying sensible local defaults.
func Load() Config {
	return Config{
		LogLevel: shared.Getenv("LOG_LEVEL", "info"),

		KafkaBrokers:        shared.GetenvList("KAFKA_BROKERS", []string{"localhost:9092"}),
		TicksTopic:          shared.Getenv("KAFKA_TOPIC_TICKS", "market.ticks.raw"),
		DepthTopic:          shared.Getenv("KAFKA_TOPIC_DEPTH", "market.depth.raw"),
		DepthEnabled:        !strings.EqualFold(strings.TrimSpace(shared.Getenv("INGEST_DEPTH_ENABLED", "true")), "false"),
		LiquidationsTopic:   shared.Getenv("KAFKA_TOPIC_LIQUIDATIONS", "market.liquidations.raw"),
		LiquidationsEnabled: !strings.EqualFold(strings.TrimSpace(shared.Getenv("INGEST_LIQUIDATIONS_ENABLED", "true")), "false"),

		RedisAddr:         shared.Getenv("REDIS_ADDR", "localhost:6379"),
		RedisPassword:     shared.GetenvSecret("REDIS_PASSWORD", ""),
		RedisPasswordFile: strings.TrimSpace(os.Getenv("REDIS_PASSWORD_FILE")) != "",
		RedisDB:           shared.GetenvInt("REDIS_DB", 0),
		RedisTLS:          strings.EqualFold(strings.TrimSpace(shared.Getenv("REDIS_TLS_ENABLED", "false")), "true"),

		BinanceBaseURL:  shared.Getenv("BINANCE_BASE_URL", "https://api.binance.com"),
		CoinbaseBaseURL: shared.Getenv("COINBASE_BASE_URL", "https://api.exchange.coinbase.com"),

		WebSocketEnabled:        !strings.EqualFold(strings.TrimSpace(shared.Getenv("INGEST_WEBSOCKET_ENABLED", "true")), "false"),
		BinanceStreamURL:        shared.Getenv("BINANCE_STREAM_URL", "wss://stream.binance.com:9443/stream"),
		CoinbaseStreamURL:       shared.Getenv("COINBASE_STREAM_URL", "wss://ws-feed.exchange.coinbase.com"),
		BinanceFuturesStreamURL: shared.Getenv("BINANCE_FUTURES_STREAM_URL", "wss://fstream.binance.com/ws"),
		StreamFlush:             streamFlush(shared.GetenvDuration("INGEST_STREAM_FLUSH_SECONDS", 1)),

		Symbols:      shared.GetenvList("INGEST_SYMBOLS", []string{"BTCUSDT", "ETHUSDT"}),
		PollInterval: shared.GetenvDuration("INGEST_POLL_INTERVAL_SECONDS", 15),

		LargePrintNotional: largePrintNotional(shared.Getenv("INGEST_LARGE_PRINT_NOTIONAL", "100000")),

		OTLPEndpoint:  shared.Getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4317"),
		OTLPNamespace: shared.Getenv("OTEL_SERVICE_NAMESPACE", "cryptoscope"),
		MetricsAddr:   ":" + shared.Getenv("PROMETHEUS_METRICS_PORT", "9100"),
	}
}

// largePrintNotional parses the large-print threshold. A malformed or negative
// value disables collection instead of silently forwarding every trade, which
// would bloat every Kafka record.
func largePrintNotional(raw string) float64 {
	value, err := strconv.ParseFloat(strings.TrimSpace(raw), 64)
	if err != nil || value < 0 {
		return 0
	}
	return value
}

// streamFlush keeps the publish cadence at one second or more. The pipeline's
// dedupe key includes the second, so a shorter cadence would publish ticks the
// batcher cannot separate.
func streamFlush(value time.Duration) time.Duration {
	if value < time.Second {
		return time.Second
	}
	return value
}

// Validate rejects unsecured Redis settings in production deployments.
func (c Config) Validate() error {
	if !shared.IsProduction() {
		return nil
	}
	if !c.RedisPasswordFile || strings.TrimSpace(c.RedisPassword) == "" {
		return fmt.Errorf("REDIS_PASSWORD_FILE is required in production")
	}
	if !c.RedisTLS {
		return fmt.Errorf("REDIS_TLS_ENABLED must be true in production")
	}
	if c.WebSocketEnabled {
		// Providers publish trade streams over TLS; an insecure stream URL
		// in production would put unauthenticated market data on the wire.
		if !strings.HasPrefix(strings.ToLower(c.BinanceStreamURL), "wss://") {
			return fmt.Errorf("BINANCE_STREAM_URL must use wss:// in production")
		}
		if !strings.HasPrefix(strings.ToLower(c.CoinbaseStreamURL), "wss://") {
			return fmt.Errorf("COINBASE_STREAM_URL must use wss:// in production")
		}
		if c.LiquidationsEnabled && !strings.HasPrefix(strings.ToLower(c.BinanceFuturesStreamURL), "wss://") {
			return fmt.Errorf("BINANCE_FUTURES_STREAM_URL must use wss:// in production")
		}
	}
	return nil
}
