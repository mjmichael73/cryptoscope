// Command processor runs the stream processing service. It consumes raw ticks
// from Kafka, archives them, folds them into candles, and persists the closed
// candles to ClickHouse for the analytics read side.
package main

import (
	"context"
	"errors"
	"log/slog"
	"os"
	"os/signal"
	"sync"
	"syscall"
	"time"

	"github.com/mojimich2015/cryptoscope/libs/go/healthcheck"
	"github.com/mojimich2015/cryptoscope/libs/go/kafka"
	"github.com/mojimich2015/cryptoscope/libs/go/logging"
	"github.com/mojimich2015/cryptoscope/libs/go/metrics"
	"github.com/mojimich2015/cryptoscope/libs/go/tracing"
	"github.com/mojimich2015/cryptoscope/services/stream-processor/internal/aggregate"
	"github.com/mojimich2015/cryptoscope/services/stream-processor/internal/config"
	"github.com/mojimich2015/cryptoscope/services/stream-processor/internal/domain"
	"github.com/mojimich2015/cryptoscope/services/stream-processor/internal/etl"
	"github.com/mojimich2015/cryptoscope/services/stream-processor/internal/store"
)

func main() {
	cfg := config.Load()
	healthcheck.MaybeRun(os.Args, "http://127.0.0.1"+cfg.MetricsAddr+"/metrics")
	logger := logging.New("stream-processor", cfg.LogLevel)
	if err := cfg.Validate(); err != nil {
		logger.Error("invalid configuration", "error", err)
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
		ServiceName:  "stream-processor",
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

	archive, err := store.NewMongoArchive(ctx, cfg.MongoURI, cfg.MongoDB)
	if err != nil {
		logger.Error("mongo connect failed", "error", err)
		os.Exit(1)
	}

	candles, err := store.NewClickHouseCandles(ctx, cfg.ClickHouseAddr, cfg.ClickHouseDB, cfg.ClickHouseUser, cfg.ClickHousePassword)
	if err != nil {
		logger.Error("clickhouse connect failed", "error", err)
		os.Exit(1)
	}

	aggregator := aggregate.New(cfg.Intervals)
	producer := kafka.NewProducerWithTransport(cfg.KafkaBrokers, cfg.EventsTopic, kafkaTransport)
	defer producer.Close()

	deadLetters := kafka.NewProducerWithTransport(cfg.KafkaBrokers, cfg.DeadLetterTopic, kafkaTransport)
	defer deadLetters.Close()

	// The candle store also owns the large_prints table, so one ClickHouse
	// connection serves both writes.
	proc := etl.New(etl.Options{
		Aggregator:  aggregator,
		Archive:     archive,
		Candles:     candles,
		Prints:      candles,
		Publisher:   producer,
		DeadLetters: deadLetters,
		EventsTopic: cfg.EventsTopic,
		TenantID:    cfg.TenantID,
		Logger:      logger,
	})

	consumer := kafka.NewConsumerWithTransport(cfg.KafkaBrokers, cfg.TicksTopic, cfg.ConsumerGroup, kafkaTransport)
	defer consumer.Close()

	depthConsumer := kafka.NewConsumerWithTransport(cfg.KafkaBrokers, cfg.DepthTopic, cfg.ConsumerGroup+"-depth", kafkaTransport)
	defer depthConsumer.Close()
	depthProc := etl.NewDepth(candles, producer, cfg.EventsTopic, cfg.TenantID, logger)

	liquidationConsumer := kafka.NewConsumerWithTransport(cfg.KafkaBrokers, cfg.LiquidationsTopic, cfg.ConsumerGroup+"-liquidations", kafkaTransport)
	defer liquidationConsumer.Close()
	liquidationProc := etl.NewLiquidations(candles, producer, cfg.EventsTopic, cfg.TenantID, logger)

	logger.Info("stream processor starting",
		"topic", cfg.TicksTopic,
		"depth_topic", cfg.DepthTopic,
		"liquidations_topic", cfg.LiquidationsTopic,
		"dead_letter_topic", cfg.DeadLetterTopic,
		"group", cfg.ConsumerGroup,
		"intervals", cfg.Intervals,
	)

	// Ticks, depth, and liquidations are independent pipelines: one outage
	// must not stop candle aggregation, and each consumer commits its own
	// offsets.
	runCtx, cancel := context.WithCancel(ctx)
	var runWG sync.WaitGroup
	runWG.Add(3)
	go func() {
		defer runWG.Done()
		if err := run(runCtx, consumer, proc, logger); err != nil && !errors.Is(err, context.Canceled) {
			logger.Error("tick consumer stopped with error", "error", err)
			cancel()
		}
	}()
	go func() {
		defer runWG.Done()
		if err := run(runCtx, depthConsumer, depthProc, logger); err != nil && !errors.Is(err, context.Canceled) {
			logger.Error("depth consumer stopped with error", "error", err)
			cancel()
		}
	}()
	go func() {
		defer runWG.Done()
		if err := run(runCtx, liquidationConsumer, liquidationProc, logger); err != nil && !errors.Is(err, context.Canceled) {
			logger.Error("liquidation consumer stopped with error", "error", err)
			cancel()
		}
	}()
	runWG.Wait()
	cancel()

	flushCtx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if err := proc.Flush(flushCtx); err != nil {
		logger.Error("flush on shutdown failed", "error", err)
	}
	logger.Info("stream processor stopped cleanly")
}

// messageConsumer is the Kafka surface the processing loop needs.
type messageConsumer interface {
	Fetch(ctx context.Context) (kafka.Message, error)
	Commit(ctx context.Context, msg kafka.Message) error
}

// messageHandler processes one decoded message.
type messageHandler interface {
	Handle(ctx context.Context, msg domain.Message) error
}

func run(ctx context.Context, consumer messageConsumer, proc messageHandler, logger *slog.Logger) error {
	for {
		msg, err := consumer.Fetch(ctx)
		if err != nil {
			return err
		}
		message := domain.Message{
			Topic:     msg.Topic,
			Partition: msg.Partition,
			Offset:    msg.Offset,
			Key:       msg.Key,
			Value:     msg.Value,
		}
		if err := proc.Handle(ctx, message); err != nil {
			// Do not commit the offset so the message is retried on redelivery.
			logger.Error("handling tick failed, will retry", "error", err)
			continue
		}
		if err := consumer.Commit(ctx, msg); err != nil {
			logger.Error("commit failed", "error", err)
		}
	}
}
