// Package config loads the stream processor configuration from the environment.
package config

import (
	"fmt"
	"regexp"

	shared "github.com/mojimich2015/cryptoscope/libs/go/config"
	"github.com/mojimich2015/cryptoscope/services/stream-processor/internal/aggregate"
)

// intervalsEnvVar is the environment variable the processor reads. Every
// deployment manifest must use this exact name; TestDeploymentFilesSetThe
// IntervalsEnvVar guards that contract.
const intervalsEnvVar = "PROCESSOR_INTERVALS"

// Tenant ids are UUIDs throughout the platform: the gateway forwards a UUID
// claim, and the command and alert services store tenant columns as UUIDs.
var tenantIDPattern = regexp.MustCompile(
	`^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$`,
)

// Config holds everything the stream processor needs to run.
type Config struct {
	LogLevel string

	KafkaBrokers      []string
	TicksTopic        string
	DepthTopic        string
	LiquidationsTopic string
	DeadLetterTopic   string
	ConsumerGroup     string
	EventsTopic       string

	MongoURI string
	MongoDB  string

	ClickHouseAddr     string
	ClickHouseDB       string
	ClickHouseUser     string
	ClickHousePassword string

	Intervals []string
	TenantID  string

	OTLPEndpoint  string
	OTLPNamespace string
	MetricsAddr   string
}

// Load reads the configuration with local defaults.
func Load() Config {
	return Config{
		LogLevel: shared.Getenv("LOG_LEVEL", "info"),

		KafkaBrokers:      shared.GetenvList("KAFKA_BROKERS", []string{"localhost:9092"}),
		TicksTopic:        shared.Getenv("KAFKA_TOPIC_TICKS", "market.ticks.raw"),
		DepthTopic:        shared.Getenv("KAFKA_TOPIC_DEPTH", "market.depth.raw"),
		LiquidationsTopic: shared.Getenv("KAFKA_TOPIC_LIQUIDATIONS", "market.liquidations.raw"),
		DeadLetterTopic:   shared.Getenv("KAFKA_TOPIC_TICKS_DLQ", "market.ticks.dlq"),
		ConsumerGroup:     shared.Getenv("KAFKA_CONSUMER_GROUP", "cryptoscope") + "-processor",
		EventsTopic:       shared.Getenv("KAFKA_TOPIC_EVENTS", "domain.events"),

		MongoURI: shared.GetenvSecret("MONGO_URI", "mongodb://localhost:27017"),
		MongoDB:  shared.Getenv("MONGO_DB", "cryptoscope"),

		ClickHouseAddr:     shared.Getenv("CLICKHOUSE_ADDR", "localhost:9000"),
		ClickHouseDB:       shared.Getenv("CLICKHOUSE_DB", "cryptoscope"),
		ClickHouseUser:     shared.GetenvSecret("CLICKHOUSE_USER", "cryptoscope"),
		ClickHousePassword: shared.GetenvSecret("CLICKHOUSE_PASSWORD", "cryptoscope"),

		Intervals: shared.GetenvList(intervalsEnvVar, []string{"1m", "5m", "1h"}),
		TenantID:  shared.Getenv("TENANT_ID", "00000000-0000-0000-0000-000000000001"),

		OTLPEndpoint:  shared.Getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4317"),
		OTLPNamespace: shared.Getenv("OTEL_SERVICE_NAMESPACE", "cryptoscope"),
		MetricsAddr:   ":" + shared.Getenv("PROMETHEUS_METRICS_PORT", "9101"),
	}
}

// Validate rejects configuration that would otherwise fail silently: a tenant
// id that cannot match the platform's UUID tenant identity, an empty interval
// list, or an interval the aggregator would ignore.
func (c Config) Validate() error {
	if !tenantIDPattern.MatchString(c.TenantID) {
		return fmt.Errorf(
			"TENANT_ID %q must be a UUID matching the gateway tenant claim", c.TenantID,
		)
	}
	if len(c.Intervals) == 0 {
		return fmt.Errorf("%s must name at least one interval", intervalsEnvVar)
	}
	for _, interval := range c.Intervals {
		if _, ok := aggregate.IntervalMs[interval]; !ok {
			return fmt.Errorf("%s contains unsupported interval %q", intervalsEnvVar, interval)
		}
	}
	return nil
}
