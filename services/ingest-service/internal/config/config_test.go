package config

import (
	"testing"
	"time"
)

func TestValidateRedisProductionRequirements(t *testing.T) {
	t.Setenv("CRYPTOSCOPE_ENV", "production")
	cfg := Config{RedisPassword: "secret", RedisPasswordFile: true}
	if err := cfg.Validate(); err == nil {
		t.Fatal("expected production Redis TLS to be required")
	}
	cfg.RedisTLS = true
	cfg.RedisPasswordFile = false
	if err := cfg.Validate(); err == nil {
		t.Fatal("expected production Redis password to come from a secret file")
	}
	cfg.RedisPasswordFile = true
	if err := cfg.Validate(); err != nil {
		t.Fatalf("expected secure Redis config to validate, got %v", err)
	}
	t.Setenv("CRYPTOSCOPE_ENV", "local")
	if err := (Config{}).Validate(); err != nil {
		t.Fatalf("expected local development config to validate, got %v", err)
	}
}

func TestValidateRequiresSecureStreamURLsInProduction(t *testing.T) {
	t.Setenv("CRYPTOSCOPE_ENV", "production")
	cfg := Config{
		RedisPassword:     "secret",
		RedisPasswordFile: true,
		RedisTLS:          true,
		WebSocketEnabled:  true,
		BinanceStreamURL:  "ws://stream.binance.com/stream",
		CoinbaseStreamURL: "wss://ws-feed.exchange.coinbase.com",
	}
	if err := cfg.Validate(); err == nil {
		t.Fatal("expected a plaintext Binance stream URL to be rejected")
	}

	cfg.BinanceStreamURL = "wss://stream.binance.com/stream"
	if err := cfg.Validate(); err != nil {
		t.Fatalf("expected secure stream URLs to validate, got %v", err)
	}

	cfg.CoinbaseStreamURL = "ws://ws-feed.exchange.coinbase.com"
	if err := cfg.Validate(); err == nil {
		t.Fatal("expected a plaintext Coinbase stream URL to be rejected")
	}

	// The check only applies when streams are enabled.
	cfg.WebSocketEnabled = false
	if err := cfg.Validate(); err != nil {
		t.Fatalf("expected insecure stream URLs to be ignored when streams are off, got %v", err)
	}
}

func TestLoadReadsRESTPollingWhenStreamsAreDisabled(t *testing.T) {
	t.Setenv("INGEST_WEBSOCKET_ENABLED", "false")

	if cfg := Load(); cfg.WebSocketEnabled {
		t.Fatal("expected REST polling when streams are explicitly disabled")
	}
}

func TestLoadReadsWebSocketSettings(t *testing.T) {
	t.Setenv("INGEST_WEBSOCKET_ENABLED", "true")
	t.Setenv("BINANCE_STREAM_URL", "ws://localhost:9000/stream")
	t.Setenv("COINBASE_STREAM_URL", "ws://localhost:9001")
	t.Setenv("INGEST_STREAM_FLUSH_SECONDS", "3")

	cfg := Load()
	if !cfg.WebSocketEnabled {
		t.Fatal("expected WebSocket mode to be enabled")
	}
	if cfg.BinanceStreamURL != "ws://localhost:9000/stream" {
		t.Fatalf("unexpected Binance stream URL %q", cfg.BinanceStreamURL)
	}
	if cfg.CoinbaseStreamURL != "ws://localhost:9001" {
		t.Fatalf("unexpected Coinbase stream URL %q", cfg.CoinbaseStreamURL)
	}
	if cfg.StreamFlush != 3*time.Second {
		t.Fatalf("expected a 3s flush, got %v", cfg.StreamFlush)
	}
}

func TestLoadDefaultsToWebSocketStreamsAndOneSecondFlush(t *testing.T) {
	t.Setenv("INGEST_WEBSOCKET_ENABLED", "")
	t.Setenv("INGEST_STREAM_FLUSH_SECONDS", "0")

	cfg := Load()
	if !cfg.WebSocketEnabled {
		t.Fatal("expected WebSocket streams to be enabled by default")
	}
	// The pipeline dedupe key is per second, so a sub-second cadence is raised
	// rather than publishing ticks the batcher cannot separate.
	if cfg.StreamFlush < time.Second {
		t.Fatalf("expected at least a one-second flush, got %v", cfg.StreamFlush)
	}
}
