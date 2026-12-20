// Command ingest runs the market data ingestion service. It consumes the
// public market data trade streams (or polls the REST trade endpoints when
// INGEST_WEBSOCKET_ENABLED=false), drops duplicates, and publishes normalized
// ticks to Kafka.
package main

import (
	"context"
	"crypto/tls"
	"os"
	"os/signal"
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
	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/registry"
	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/source"
	"github.com/mojimich2015/cryptoscope/services/ingest-service/internal/telemetry"
)

func main() {
	cfg := config.Load()
	healthcheck.MaybeRun(os.Args, "http://127.0.0.1"+cfg.MetricsAddr+"/metrics")
	logger := logging.New("ingest-service", cfg.LogLevel)
	if err := cfg.Validate(); err != nil {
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

	// Depth snapshots go to their own topic so the tick pipeline's consumer
	// group is untouched and depth can be disabled or replayed independently.
	var depthProducer *kafka.Producer
	if cfg.WebSocketEnabled && cfg.DepthEnabled {
		depthProducer = kafka.NewProducerWithTransport(cfg.KafkaBrokers, cfg.DepthTopic, kafkaTransport)
		defer depthProducer.Close()
	}

	// Forced orders get their own topic and producer for the same reason.
	var liquidationProducer *kafka.Producer
	if cfg.WebSocketEnabled && cfg.LiquidationsEnabled {
		liquidationProducer = kafka.NewProducerWithTransport(cfg.KafkaBrokers, cfg.LiquidationsTopic, kafkaTransport)
		defer liquidationProducer.Close()
	}

	proc := pipeline.New(deduper, producer, logger)

	// Trade cursors are persisted so a restart resumes from the last counted
	// trade instead of re-seeding from the provider's newest id and skipping
	// everything that traded while the process was down.
	cursors := cursor.NewRedisStore(redisClient, "ingest:cursors", cursor.DefaultTTL)

	// Coverage snapshots persist the last outcome per (source, symbol) so the
	// current dark/covered state is still answerable after a restart.
	coverageStore := coverage.NewRedisStore(redisClient, "ingest:coverage", coverage.DefaultTTL)
	symbolRegistry := registry.New(registry.RedisSet{Client: redisClient}, cfg.Symbols)
	if err := symbolRegistry.Seed(ctx, cfg.Symbols); err != nil {
		logger.Warn("could not seed registered market symbols", "error", err)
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
		err := symbolRegistry.Run(ctx, logger, 5*time.Second, func(runCtx context.Context, symbols []string) error {
			runner := pipeline.NewStreamRunner(streams, symbols, cfg.StreamFlush, proc, logger)
			runner.SetLargePrintNotional(cfg.LargePrintNotional)
			runner.SetTickMetrics(recorder)
			if depthProducer != nil {
				depthRunner := pipeline.NewDepthRunner(
					[]source.DepthStream{
						source.NewBinanceDepthStream(source.StreamConfig{
							URL:    cfg.BinanceStreamURL,
							Logger: logger,
						}),
						source.NewCoinbaseDepthStream(source.StreamConfig{
							URL:    cfg.CoinbaseStreamURL,
							Logger: logger,
						}),
					},
					symbols,
					depthProducer,
					logger,
				)
				go func() {
					if err := depthRunner.Run(runCtx); err != nil && err != context.Canceled {
						logger.Error("depth runner stopped with error", "error", err)
					}
				}()
			}
			if liquidationProducer != nil {
				liquidationRunner := pipeline.NewLiquidationRunner(
					[]source.LiquidationStream{
						source.NewBinanceForceOrderStream(source.StreamConfig{
							URL:    cfg.BinanceFuturesStreamURL,
							Logger: logger,
						}),
					},
					symbols,
					liquidationProducer,
					logger,
				)
				go func() {
					if err := liquidationRunner.Run(runCtx); err != nil && err != context.Canceled {
						logger.Error("liquidation runner stopped with error", "error", err)
					}
				}()
			}
			logger.Info("ingest service starting with WebSocket trade streams",
				"symbols", symbols,
				"flush", cfg.StreamFlush.String(),
				"topic", cfg.TicksTopic,
				"depth_topic", cfg.DepthTopic,
				"depth_enabled", depthProducer != nil,
				"liquidations_topic", cfg.LiquidationsTopic,
				"liquidations_enabled", liquidationProducer != nil,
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
		err := symbolRegistry.Run(ctx, logger, 5*time.Second, func(runCtx context.Context, symbols []string) error {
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
