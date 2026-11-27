package config

import (
	"fmt"
	"net/url"
	"os"
	"strconv"
	"strings"
	"time"

	shared "github.com/mojimich2015/cryptoscope/libs/go/config"
)

type Config struct {
	LogLevel string
	DevMode  bool

	HTTPPort    string
	MetricsPort string
	GRPCAddr    string
	QueryHTTP   string
	CommandHTTP string
	AlertHTTP   string

	RedisAddr         string
	RedisPassword     string
	RedisPasswordFile bool
	RedisDB           int
	RedisTLS          bool

	JWKSURL  string
	Issuer   string
	Audience string

	RateLimitPerMinute int
	RateLimitBurst     int

	CORSAllowedOrigins []string

	// StreamTokenSecret signs short-lived SSE stream tokens. It must be shared
	// by every gateway replica so a token minted by one replica verifies on
	// another.
	StreamTokenSecret string
	StreamTokenTTL    time.Duration

	// InternalAuthToken is presented to the query, command, and alert services
	// so they can reject callers that bypass the gateway.
	InternalAuthToken string

	OTLPEndpoint  string
	OTLPNamespace string
}

func Load() Config {
	return Config{
		LogLevel: shared.Getenv("LOG_LEVEL", "info"),

		HTTPPort:    ":" + shared.Getenv("API_GATEWAY_HTTP_PORT", "8080"),
		MetricsPort: ":" + shared.Getenv("PROMETHEUS_METRICS_PORT", "9101"),
		GRPCAddr:    shared.Getenv("QUERY_SERVICE_GRPC_ADDR", "localhost:9001"),
		QueryHTTP:   shared.Getenv("QUERY_SERVICE_HTTP_ADDR", "http://localhost:8001"),
		CommandHTTP: shared.Getenv("COMMAND_SERVICE_HTTP_ADDR", "http://localhost:8002"),
		AlertHTTP:   shared.Getenv("ALERT_SERVICE_HTTP_ADDR", "http://localhost:8003"),

		RedisAddr:         shared.Getenv("REDIS_ADDR", "localhost:6379"),
		RedisPassword:     shared.GetenvSecret("REDIS_PASSWORD", ""),
		RedisPasswordFile: strings.TrimSpace(os.Getenv("REDIS_PASSWORD_FILE")) != "",
		RedisDB:           shared.GetenvInt("REDIS_DB", 0),
		RedisTLS:          ParseBoolEnv(shared.Getenv("REDIS_TLS_ENABLED", "false")),

		DevMode: shared.Getenv("DEV_MODE", "false") == "true",

		JWKSURL:  shared.Getenv("KEYCLOAK_JWKS_URL", "http://localhost:8080/realms/cryptoscope/protocol/openid-connect/certs"),
		Issuer:   shared.Getenv("KEYCLOAK_ISSUER", "http://localhost:8080/realms/cryptoscope"),
		Audience: shared.Getenv("KEYCLOAK_AUDIENCE", "cryptoscope-api"),

		RateLimitPerMinute: shared.GetenvInt("RATE_LIMIT_REQUESTS_PER_MINUTE", 120),
		RateLimitBurst:     shared.GetenvInt("RATE_LIMIT_BURST", 40),

		CORSAllowedOrigins: parseCORSOrigins(shared.Getenv("CORS_ALLOWED_ORIGINS", "")),

		StreamTokenSecret: loadOptionalSecret("STREAM_TOKEN_SECRET", ""),
		StreamTokenTTL:    shared.GetenvDuration("STREAM_TOKEN_TTL_SECONDS", 60),

		InternalAuthToken: loadOptionalSecret("INTERNAL_AUTH_TOKEN", ""),

		OTLPEndpoint:  shared.Getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4317"),
		OTLPNamespace: shared.Getenv("OTEL_SERVICE_NAMESPACE", "cryptoscope"),
	}
}

// Validate rejects configurations that could disable authentication or make
// JWT verification impossible. Development mode is only permitted when the
// environment is explicitly a development one, so staging, production, and an
// unset environment all fail closed if the auth bypass is left enabled.
func (c Config) Validate(environment string) error {
	env := strings.ToLower(strings.TrimSpace(environment))
	production := env == "production"
	if production {
		if !c.RedisPasswordFile || strings.TrimSpace(c.RedisPassword) == "" {
			return fmt.Errorf("REDIS_PASSWORD_FILE is required in production")
		}
		if !c.RedisTLS {
			return fmt.Errorf("REDIS_TLS_ENABLED must be true in production")
		}
	}
	if c.DevMode && !isDevelopmentEnvironment(env) {
		return fmt.Errorf("DEV_MODE is only allowed when CRYPTOSCOPE_ENV is development (got %q)", env)
	}
	if production {
		if err := validateProductionCORSOrigins(c.CORSAllowedOrigins); err != nil {
			return err
		}
		if len(strings.TrimSpace(c.StreamTokenSecret)) < 16 {
			return fmt.Errorf("STREAM_TOKEN_SECRET must be at least 16 characters in production so every replica can verify stream tokens")
		}
		if len(strings.TrimSpace(c.InternalAuthToken)) < 16 {
			return fmt.Errorf("INTERNAL_AUTH_TOKEN must be at least 16 characters in production so downstream services can reject direct callers")
		}
	}
	if c.DevMode {
		return nil
	}
	for _, setting := range []struct{ name, value string }{
		{"KEYCLOAK_JWKS_URL", c.JWKSURL},
		{"KEYCLOAK_ISSUER", c.Issuer},
		{"KEYCLOAK_AUDIENCE", c.Audience},
	} {
		name, value := setting.name, setting.value
		if strings.TrimSpace(value) == "" {
			return fmt.Errorf("%s is required when DEV_MODE is disabled", name)
		}
	}
	u, err := url.ParseRequestURI(c.JWKSURL)
	if err != nil || u.Host == "" || (u.Scheme != "https" && u.Scheme != "http") {
		return fmt.Errorf("KEYCLOAK_JWKS_URL must be an absolute HTTP(S) URL")
	}
	issuer, err := url.ParseRequestURI(c.Issuer)
	if err != nil || issuer.Host == "" || (issuer.Scheme != "https" && issuer.Scheme != "http") {
		return fmt.Errorf("KEYCLOAK_ISSUER must be an absolute HTTP(S) URL")
	}
	return nil
}

func isDevelopmentEnvironment(env string) bool {
	switch env {
	case "development", "dev", "local", "test":
		return true
	}
	return false
}

func validateProductionCORSOrigins(origins []string) error {
	if len(origins) == 0 {
		return fmt.Errorf("CORS_ALLOWED_ORIGINS must contain at least one HTTPS origin in production")
	}
	for _, origin := range origins {
		if origin == "*" || strings.Contains(origin, "*") {
			return fmt.Errorf("CORS_ALLOWED_ORIGINS must not contain wildcard origins")
		}
		u, err := url.Parse(origin)
		if err != nil || u.Scheme != "https" || u.Host == "" || u.Opaque != "" || u.User != nil || u.Path != "" || u.RawQuery != "" || u.Fragment != "" {
			return fmt.Errorf("CORS_ALLOWED_ORIGINS entry %q must be an HTTPS origin without path, credentials, query, or fragment", origin)
		}
	}
	return nil
}

// ParseBoolEnv is a strict helper for boolean environment settings. Invalid
// values are false so production validation fails closed.
func ParseBoolEnv(value string) bool {
	parsed, err := strconv.ParseBool(strings.TrimSpace(value))
	return err == nil && parsed
}

func (c *Config) RateLimitRefresh() time.Duration {
	return time.Duration(60/c.RateLimitPerMinute) * time.Second
}

// loadOptionalSecret reads the secret from <key>_FILE when configured and
// otherwise from the environment. Unlike shared.GetenvSecret it does not
// require a file in production: deployments may supply the value through a
// platform secret reference, and Config.Validate rejects an empty value there.
func loadOptionalSecret(key, fallback string) string {
	if path := strings.TrimSpace(os.Getenv(key + "_FILE")); path != "" {
		b, err := os.ReadFile(path)
		if err != nil {
			panic(fmt.Errorf("read secret file for %s: %w", key, err))
		}
		value := strings.TrimRight(string(b), "\r\n")
		if value == "" {
			panic(fmt.Errorf("secret file for %s is empty", key))
		}
		return value
	}
	return shared.Getenv(key, fallback)
}

func parseCORSOrigins(raw string) []string {
	if raw == "" {
		return nil
	}
	origins := make([]string, 0)
	for _, o := range strings.Split(raw, ",") {
		o = strings.TrimSpace(o)
		if o != "" {
			origins = append(origins, o)
		}
	}
	return origins
}
