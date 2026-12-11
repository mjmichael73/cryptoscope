// Command ingest runs the market data ingestion service. It consumes the
// public market data trade streams (or polls the REST trade endpoints when
// INGEST_WEBSOCKET_ENABLED=false), drops duplicates, and publishes normalized
// ticks to Kafka.
package main

import (
	"context"
	"crypto/tls"
	"log/slog"
	"os"
	"os/signal"
	"sort"
	"strings"
	"syscall"
	"time"

	"github.com/redis/go-redis/v9"

	"github.com/mojimich2015/cryptoscope/libs/go/healthcheck"
	"github.com/mojimich2015/cryptoscope/libs/go/idempotency"
	"github.com/mojimich2015/cryptoscope/libs/go/kafka"
	"github.com/mojimich2015/cryptoscope/libs/go/logging"
	"github.com/mojimich2015/cryptoscope/libs/go/metrics"
	"github.com/mojimich2015/cryptoscope/libs/go/tracing"
	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/config"
	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/coverage"
	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/cursor"
	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/pipeline"
	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/source"
	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/telemetry"
)

func main() {
	cfg := config.Load()
	healthcheck.MaybeRun(os.Args, "http://127.0.0.1"+cfg.MetricsAddr+"/metrics")
	logger := logging.New("ingest-service", cfg.LogLevel)
	environment := os.Getenv("CRYPTOSCOPE_ENV")
	if err := cfg.Validate(environment); err != nil {
		logger.Error("invalid ingest configuration", "error", err)
		os.Exit(1)
	}
	kafkaConfig, err := kafka.LoadClientConfig()
	if err != nil {
		logger.Error("invalid Kafka configuration", "error", err)
		os.Exit(1)
	}
	kafkaTransport, err := kafkaConfig.Transport()
	if err != nil {
		logger.Error("invalid Kafka transport configuration", "error", err)
		os.Exit(1)
	}

	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer stop()

	shutdownTracing, err := tracing.Setup(ctx, tracing.Config{
		ServiceName:  "ingest-service",
		Namespace:    cfg.OTLPNamespace,
		OTLPEndpoint: cfg.OTLPEndpoint,
	})
	if err != nil {
		logger.Warn("tracing setup failed, continuing without traces", "error", err)
	} else {
		defer func() {
			shutdownCtx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
			defer cancel()
			_ = shutdownTracing(shutdownCtx)
		}()
	}

	metricsServer := metrics.NewServer(cfg.MetricsAddr)
	go func() {
		if err := metricsServer.Start(); err != nil {
			logger.Error("metrics server stopped", "error", err)
		}
	}()
	defer metricsServer.Close()

	// Fetch coverage metrics let operators distinguish an empty poll from a
	// poll where every requested symbol failed.
	recorder := telemetry.New(metricsServer.Registry)

	redisOptions := &redis.Options{
		Addr:     cfg.RedisAddr,
		Password: cfg.RedisPassword,
		DB:       cfg.RedisDB,
	}
	if cfg.RedisTLS {
		redisOptions.TLSConfig = &tls.Config{MinVersion: tls.VersionTLS12}
	}
	redisClient := redis.NewClient(redisOptions)
	defer redisClient.Close()

	deduper := idempotency.NewStore(redisClient, "ingest:dedupe", 24*time.Hour)

	producer := kafka.NewProducerWithTransport(cfg.KafkaBrokers, cfg.TicksTopic, kafkaTransport)
	defer producer.Close()

	proc := pipeline.New(deduper, producer, logger)

	// Trade cursors are persisted so a restart resumes from the last counted
	// trade instead of re-seeding from the provider's newest id and skipping
	// everything that traded while the process was down.
	cursors := cursor.NewRedisStore(redisClient, "ingest:cursors", cursor.DefaultTTL)

	// Coverage snapshots persist the last outcome per (source, symbol) so the
	// current dark/covered state is still answerable after a restart.
	coverageStore := coverage.NewRedisStore(redisClient, "ingest:coverage", coverage.DefaultTTL)
	for _, symbol := range cfg.Symbols {
		if err := redisClient.SAdd(ctx, registeredSymbolsKey, symbol).Err(); err != nil {
			logger.Warn("could not seed registered market symbol", "symbol", symbol, "error", err)
		}
	}

	if cfg.WebSocketEnabled {
		// Streams deliver every trade, so they replace REST polling rather than
		// running beside it: two sources for one series would double-count
		// volume in the same second.
		streams := []pipeline.TradeStream{
			source.NewBinanceTradeStream(source.StreamConfig{
				URL:         cfg.BinanceStreamURL,
				CursorStore: cursors,
				Logger:      logger,
			}),
			source.NewCoinbaseTradeStream(source.StreamConfig{
				URL:         cfg.CoinbaseStreamURL,
				CursorStore: cursors,
				Logger:      logger,
			}),
		}
		err := runWithRegisteredSymbols(ctx, redisClient, cfg.Symbols, logger, func(runCtx context.Context, symbols []string) error {
			runner := pipeline.NewStreamRunner(streams, symbols, cfg.StreamFlush, proc, logger)
			runner.SetLargePrintNotional(cfg.LargePrintNotional)
			runner.SetTickMetrics(recorder)
			logger.Info("ingest service starting with WebSocket trade streams",
				"symbols", symbols,
				"flush", cfg.StreamFlush.String(),
				"topic", cfg.TicksTopic,
			)
			return runner.Run(runCtx)
		})
		if err != nil && err != context.Canceled {
			logger.Error("stream runner stopped with error", "error", err)
			os.Exit(1)
		}
	} else {
		binance := source.NewBinanceWithCursors(cfg.BinanceBaseURL, cursors)
		binance.SetLargePrintNotional(cfg.LargePrintNotional)
		coinbase := source.NewCoinbaseWithCursors(cfg.CoinbaseBaseURL, cursors)
		coinbase.SetLargePrintNotional(cfg.LargePrintNotional)
		sources := []source.Source{binance, coinbase}
		err := runWithRegisteredSymbols(ctx, redisClient, cfg.Symbols, logger, func(runCtx context.Context, symbols []string) error {
			scheduler := pipeline.NewScheduler(sources, symbols, cfg.PollInterval, proc, recorder, logger)
			scheduler.SetCoverageStore(coverageStore)
			logger.Info("ingest service starting with REST polling",
				"symbols", symbols,
				"interval", cfg.PollInterval.String(),
				"topic", cfg.TicksTopic,
			)
			return scheduler.Run(runCtx)
		})
		if err != nil && err != context.Canceled {
			logger.Error("scheduler stopped with error", "error", err)
			os.Exit(1)
		}
	}
	logger.Info("ingest service stopped cleanly")
}

const registeredSymbolsKey = "cryptoscope:ingest:registered_symbols"

// runWithRegisteredSymbols reloads the shared market set periodically. Adding
// a symbol cancels the current worker and starts it again with the new set;
// WebSocket transports therefore reconnect with an updated subscription.
func runWithRegisteredSymbols(
	ctx context.Context,
	redisClient *redis.Client,
	defaults []string,
	logger *slog.Logger,
	run func(context.Context, []string) error,
) error {
	symbols := loadRegisteredSymbols(ctx, redisClient, defaults)
	for {
		runCtx, cancel := context.WithCancel(ctx)
		done := make(chan error, 1)
		go func(current []string) { done <- run(runCtx, current) }(symbols)
		ticker := time.NewTicker(5 * time.Second)
		restart := false
		for !restart {
			select {
			case <-ctx.Done():
				ticker.Stop()
				cancel()
				<-done
				return ctx.Err()
			case err := <-done:
				ticker.Stop()
				cancel()
				return err
			case <-ticker.C:
				next, err := readRegisteredSymbols(ctx, redisClient, defaults)
				if err != nil {
					logger.Warn("could not refresh registered market symbols", "error", err)
					continue
				}
				if sameSymbols(symbols, next) {
					continue
				}
				ticker.Stop()
				cancel()
				<-done
				symbols = next
				logger.Info("restarting ingestion with updated market symbols", "symbols", symbols)
				restart = true
			}
		}
	}
}

func loadRegisteredSymbols(ctx context.Context, redisClient *redis.Client, defaults []string) []string {
	symbols, err := readRegisteredSymbols(ctx, redisClient, defaults)
	if err != nil {
		return normalizeSymbols(defaults)
	}
	return symbols
}

func readRegisteredSymbols(ctx context.Context, redisClient *redis.Client, defaults []string) ([]string, error) {
	registered, err := redisClient.SMembers(ctx, registeredSymbolsKey).Result()
	if err != nil {
		return nil, err
	}
	return normalizeSymbols(append(append([]string(nil), defaults...), registered...)), nil
}

func normalizeSymbols(values []string) []string {
	seen := make(map[string]struct{}, len(values))
	result := make([]string, 0, len(values))
	for _, value := range values {
		symbol := strings.ToUpper(strings.TrimSpace(value))
		if symbol == "" {
			continue
		}
		if _, ok := seen[symbol]; ok {
			continue
		}
		seen[symbol] = struct{}{}
		result = append(result, symbol)
	}
	sort.Strings(result)
	return result
}

func sameSymbols(left, right []string) bool {
	if len(left) != len(right) {
		return false
	}
	for i := range left {
		if left[i] != right[i] {
			return false
		}
	}
	return true
}
