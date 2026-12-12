package config

import (
	"os"
	"path/filepath"
	"reflect"
	"testing"
	"time"
)

func TestLoadDefaults(t *testing.T) {
	cfg := Load()
	if cfg.HTTPPort != ":8080" {
		t.Fatalf("expected :8080, got %s", cfg.HTTPPort)
	}
	if cfg.MetricsPort != ":9101" {
		t.Fatalf("expected :9101, got %s", cfg.MetricsPort)
	}
	if cfg.GRPCAddr != "localhost:9001" {
		t.Fatalf("expected localhost:9001, got %s", cfg.GRPCAddr)
	}
	if cfg.CommandHTTP != "http://localhost:8002" {
		t.Fatalf("expected http://localhost:8002, got %s", cfg.CommandHTTP)
	}
	if cfg.RateLimitPerMinute != 120 {
		t.Fatalf("expected 120, got %d", cfg.RateLimitPerMinute)
	}
	if cfg.RateLimitBurst != 40 {
		t.Fatalf("expected 40, got %d", cfg.RateLimitBurst)
	}
	if cfg.StreamTokenTTL != 60*time.Second {
		t.Fatalf("expected 60s stream token TTL, got %v", cfg.StreamTokenTTL)
	}
}

func TestValidateRequiresKeycloakWhenAuthEnabled(t *testing.T) {
	cfg := Config{}
	if err := cfg.Validate("development"); err == nil {
		t.Fatal("expected missing Keycloak settings to fail validation")
	}
	cfg = Config{JWKSURL: "http://keycloak:8080/jwks", Issuer: "http://keycloak:8080/realm", Audience: "api"}
	if err := cfg.Validate("development"); err != nil {
		t.Fatalf("expected valid auth config, got %v", err)
	}
}

func TestValidateRejectsDevModeInProduction(t *testing.T) {
	cfg := Config{DevMode: true}
	if err := cfg.Validate("production"); err == nil {
		t.Fatal("expected DEV_MODE to be rejected in production")
	}
	if err := cfg.Validate("Production"); err == nil {
		t.Fatal("expected case-insensitive production environment to reject DEV_MODE")
	}
}

func TestValidateAllowsDevModeOnlyInExplicitDevelopmentEnvironments(t *testing.T) {
	for _, env := range []string{"development", "Development", "dev", "local", "test"} {
		if err := (Config{DevMode: true}).Validate(env); err != nil {
			t.Errorf("Validate(%q) rejected DEV_MODE in a development environment: %v", env, err)
		}
	}
	for _, env := range []string{"", "staging", "qa", "prod", "production", "Production"} {
		if err := (Config{DevMode: true}).Validate(env); err == nil {
			t.Errorf("Validate(%q) accepted DEV_MODE outside a development environment", env)
		}
	}
}

func TestValidateRejectsInvalidJWKSURL(t *testing.T) {
	cfg := Config{JWKSURL: "/jwks", Issuer: "http://keycloak/realm", Audience: "api"}
	if err := cfg.Validate("production"); err == nil {
		t.Fatal("expected relative JWKS URL to fail validation")
	}
}

func TestValidateRedisProductionRequirements(t *testing.T) {
	cfg := Config{
		RedisPassword:      "secret",
		RedisPasswordFile:  true,
		RedisTLS:           true,
		JWKSURL:            "https://keycloak.example/keys",
		Issuer:             "https://keycloak.example/realm",
		Audience:           "cryptoscope",
		CORSAllowedOrigins: []string{"https://app.example.com"},
		StreamTokenSecret:  "shared-stream-token-secret",
		InternalAuthToken:  "shared-internal-auth-token",
	}
	cfg.RedisPasswordFile = false
	if err := cfg.Validate("production"); err == nil {
		t.Fatal("expected production Redis password to come from a secret file")
	}
	cfg.RedisPasswordFile = true
	if err := cfg.Validate("production"); err != nil {
		t.Fatalf("expected secure Redis config to validate, got %v", err)
	}
}

func TestValidateProductionCORSOrigins(t *testing.T) {
	base := Config{
		RedisPassword:     "secret",
		RedisPasswordFile: true,
		RedisTLS:          true,
		JWKSURL:           "https://keycloak.example/keys",
		Issuer:            "https://keycloak.example/realm",
		Audience:          "cryptoscope",
		StreamTokenSecret: "shared-stream-token-secret",
		InternalAuthToken: "shared-internal-auth-token",
	}
	tests := []struct {
		name    string
		origins []string
		wantErr bool
	}{
		{name: "empty allowlist", wantErr: true},
		{name: "valid explicit origins", origins: []string{"https://app.example.com", "https://admin.example.com:8443"}},
		{name: "wildcard", origins: []string{"*"}, wantErr: true},
		{name: "wildcard subdomain", origins: []string{"https://*.example.com"}, wantErr: true},
		{name: "http origin", origins: []string{"http://app.example.com"}, wantErr: true},
		{name: "trailing slash", origins: []string{"https://app.example.com/"}, wantErr: true},
		{name: "path", origins: []string{"https://app.example.com/dashboard"}, wantErr: true},
		{name: "credentials", origins: []string{"https://user@app.example.com"}, wantErr: true},
		{name: "query", origins: []string{"https://app.example.com?x=1"}, wantErr: true},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			cfg := base
			cfg.CORSAllowedOrigins = tc.origins
			err := cfg.Validate("production")
			if (err != nil) != tc.wantErr {
				t.Fatalf("Validate(production) error = %v, wantErr %t", err, tc.wantErr)
			}
		})
	}
}

func TestValidateRequiresSharedStreamTokenSecretInProduction(t *testing.T) {
	base := Config{
		RedisPassword:      "secret",
		RedisPasswordFile:  true,
		RedisTLS:           true,
		JWKSURL:            "https://keycloak.example/keys",
		Issuer:             "https://keycloak.example/realm",
		Audience:           "cryptoscope",
		CORSAllowedOrigins: []string{"https://app.example.com"},
		InternalAuthToken:  "shared-internal-auth-token",
	}

	cfg := base
	if err := cfg.Validate("production"); err == nil {
		t.Fatal("expected production to require a stream token secret")
	}

	cfg.StreamTokenSecret = "too-short"
	if err := cfg.Validate("production"); err == nil {
		t.Fatal("expected a short stream token secret to be rejected")
	}

	cfg.StreamTokenSecret = "shared-stream-token-secret"
	if err := cfg.Validate("production"); err != nil {
		t.Fatalf("expected a shared stream token secret to validate, got %v", err)
	}

	// Development may run with an instance-local generated key.
	if err := (Config{JWKSURL: base.JWKSURL, Issuer: base.Issuer, Audience: base.Audience}).Validate("development"); err != nil {
		t.Fatalf("expected development to allow an unset stream token secret, got %v", err)
	}
}

func TestValidateRequiresInternalAuthTokenInProduction(t *testing.T) {
	base := Config{
		RedisPassword:      "secret",
		RedisPasswordFile:  true,
		RedisTLS:           true,
		JWKSURL:            "https://keycloak.example/keys",
		Issuer:             "https://keycloak.example/realm",
		Audience:           "cryptoscope",
		CORSAllowedOrigins: []string{"https://app.example.com"},
		StreamTokenSecret:  "shared-stream-token-secret",
	}

	if err := base.Validate("production"); err == nil {
		t.Fatal("expected production to require an internal auth token")
	}

	base.InternalAuthToken = "too-short"
	if err := base.Validate("production"); err == nil {
		t.Fatal("expected a short internal auth token to be rejected")
	}

	base.InternalAuthToken = "shared-internal-auth-token"
	if err := base.Validate("production"); err != nil {
		t.Fatalf("expected a shared internal auth token to validate, got %v", err)
	}

	// Local development may run without the token; downstream services then
	// leave their check disabled.
	dev := Config{JWKSURL: base.JWKSURL, Issuer: base.Issuer, Audience: base.Audience}
	if err := dev.Validate("development"); err != nil {
		t.Fatalf("expected development to allow an unset internal auth token, got %v", err)
	}
}

func TestParseBoolEnv(t *testing.T) {
	for _, tc := range []struct {
		value string
		want  bool
	}{{"true", true}, {"TRUE", true}, {"1", true}, {"false", false}, {"invalid", false}} {
		if got := ParseBoolEnv(tc.value); got != tc.want {
			t.Errorf("ParseBoolEnv(%q) = %t, want %t", tc.value, got, tc.want)
		}
	}
}

func TestLoadFromEnv(t *testing.T) {
	os.Setenv("API_GATEWAY_HTTP_PORT", "9090")
	os.Setenv("QUERY_SERVICE_GRPC_ADDR", "query:9001")
	os.Setenv("COMMAND_SERVICE_HTTP_ADDR", "http://command:8002")
	os.Setenv("RATE_LIMIT_REQUESTS_PER_MINUTE", "200")
	os.Setenv("RATE_LIMIT_BURST", "50")
	defer func() {
		os.Unsetenv("API_GATEWAY_HTTP_PORT")
		os.Unsetenv("QUERY_SERVICE_GRPC_ADDR")
		os.Unsetenv("COMMAND_SERVICE_HTTP_ADDR")
		os.Unsetenv("RATE_LIMIT_REQUESTS_PER_MINUTE")
		os.Unsetenv("RATE_LIMIT_BURST")
	}()

	cfg := Load()
	if cfg.HTTPPort != ":9090" {
		t.Fatalf("expected :9090, got %s", cfg.HTTPPort)
	}
	if cfg.GRPCAddr != "query:9001" {
		t.Fatalf("expected query:9001, got %s", cfg.GRPCAddr)
	}
	if cfg.CommandHTTP != "http://command:8002" {
		t.Fatalf("expected http://command:8002, got %s", cfg.CommandHTTP)
	}
	if cfg.RateLimitPerMinute != 200 {
		t.Fatalf("expected 200, got %d", cfg.RateLimitPerMinute)
	}
	if cfg.RateLimitBurst != 50 {
		t.Fatalf("expected 50, got %d", cfg.RateLimitBurst)
	}
}

func TestRateLimitRefresh(t *testing.T) {
	cfg := Config{RateLimitPerMinute: 30}
	if got := cfg.RateLimitRefresh(); got != 2*time.Second {
		t.Fatalf("expected 2s, got %v", got)
	}
	// Whole-second truncation: the default 120 requests/minute yields zero.
	cfg = Config{RateLimitPerMinute: 120}
	if got := cfg.RateLimitRefresh(); got != 0 {
		t.Fatalf("expected 0s, got %v", got)
	}
}

func TestParseCORSOrigins(t *testing.T) {
	if got := parseCORSOrigins(""); got != nil {
		t.Fatalf("expected nil for an empty string, got %v", got)
	}
	got := parseCORSOrigins(" https://a.example , ,https://b.example ")
	if len(got) != 2 || got[0] != "https://a.example" || got[1] != "https://b.example" {
		t.Fatalf("unexpected origins: %v", got)
	}
}

func assertPanics(t *testing.T, fn func()) {
	t.Helper()
	defer func() {
		if recover() == nil {
			t.Fatal("expected a panic")
		}
	}()
	fn()
}

func TestLoadOptionalSecretReadsTheFile(t *testing.T) {
	file := filepath.Join(t.TempDir(), "secret")
	if err := os.WriteFile(file, []byte("from-file\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	t.Setenv("TEST_SECRET_FILE", file)

	if got := loadOptionalSecret("TEST_SECRET", "fallback"); got != "from-file" {
		t.Fatalf("expected from-file, got %q", got)
	}
}

func TestLoadOptionalSecretFallsBackToEnv(t *testing.T) {
	t.Setenv("TEST_SECRET_FILE", "")
	t.Setenv("TEST_SECRET", "from-env")

	if got := loadOptionalSecret("TEST_SECRET", "fallback"); got != "from-env" {
		t.Fatalf("expected from-env, got %q", got)
	}
}

func TestLoadOptionalSecretPanicsOnAnUnreadableFile(t *testing.T) {
	t.Setenv("TEST_SECRET_FILE", "/does/not/exist")

	assertPanics(t, func() { loadOptionalSecret("TEST_SECRET", "") })
}

func TestLoadOptionalSecretPanicsOnAnEmptyFile(t *testing.T) {
	file := filepath.Join(t.TempDir(), "empty")
	if err := os.WriteFile(file, nil, 0o600); err != nil {
		t.Fatal(err)
	}
	t.Setenv("TEST_SECRET_FILE", file)

	assertPanics(t, func() { loadOptionalSecret("TEST_SECRET", "") })
}

func TestValidateRejectsInvalidIssuerURL(t *testing.T) {
	cfg := Config{JWKSURL: "https://keycloak.example/keys", Issuer: "/realm", Audience: "api"}

	if err := cfg.Validate("development"); err == nil {
		t.Fatal("expected a relative issuer URL to fail validation")
	}
}


func TestLoadReadsEveryVariable(t *testing.T) {
	for _, key := range []string{"CRYPTOSCOPE_ENV", "APP_ENV", "ENVIRONMENT"} {
		t.Setenv(key, "")
	}
	passwordFile := filepath.Join(t.TempDir(), "redis-password")
	if err := os.WriteFile(passwordFile, []byte("file-password\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	for key, value := range map[string]string{
		"LOG_LEVEL":                     "debug",
		"API_GATEWAY_HTTP_PORT":          "9999",
		"PROMETHEUS_METRICS_PORT":        "9998",
		"QUERY_SERVICE_GRPC_ADDR":        "query:9001",
		"QUERY_SERVICE_HTTP_ADDR":        "http://query:8001",
		"COMMAND_SERVICE_HTTP_ADDR":      "http://command:8002",
		"ALERT_SERVICE_HTTP_ADDR":        "http://alert:8003",
		"REDIS_ADDR":                    "redis:6380",
		"REDIS_PASSWORD_FILE":           passwordFile,
		"REDIS_DB":                      "3",
		"REDIS_TLS_ENABLED":              "true",
		"DEV_MODE":                      "true",
		"KEYCLOAK_JWKS_URL":             "https://kc.example/keys",
		"KEYCLOAK_ISSUER":               "https://kc.example/realm",
		"KEYCLOAK_AUDIENCE":             "cryptoscope-api",
		"RATE_LIMIT_REQUESTS_PER_MINUTE": "77",
		"RATE_LIMIT_BURST":               "11",
		"CORS_ALLOWED_ORIGINS":           "https://a.example, https://b.example",
		"STREAM_TOKEN_SECRET":           "stream-secret",
		"STREAM_TOKEN_TTL_SECONDS":      "90",
		"INTERNAL_AUTH_TOKEN":           "internal-secret",
		"OTEL_EXPORTER_OTLP_ENDPOINT":    "http://otel:4317",
		"OTEL_SERVICE_NAMESPACE":         "ns",
	} {
		t.Setenv(key, value)
	}

	cfg := Load()

	checks := []struct {
		name string
		got  any
		want any
	}{
		{"LogLevel", cfg.LogLevel, "debug"},
		{"HTTPPort", cfg.HTTPPort, ":9999"},
		{"MetricsPort", cfg.MetricsPort, ":9998"},
		{"GRPCAddr", cfg.GRPCAddr, "query:9001"},
		{"QueryHTTP", cfg.QueryHTTP, "http://query:8001"},
		{"CommandHTTP", cfg.CommandHTTP, "http://command:8002"},
		{"AlertHTTP", cfg.AlertHTTP, "http://alert:8003"},
		{"RedisAddr", cfg.RedisAddr, "redis:6380"},
		{"RedisPassword", cfg.RedisPassword, "file-password"},
		{"RedisPasswordFile", cfg.RedisPasswordFile, true},
		{"RedisDB", cfg.RedisDB, 3},
		{"RedisTLS", cfg.RedisTLS, true},
		{"DevMode", cfg.DevMode, true},
		{"JWKSURL", cfg.JWKSURL, "https://kc.example/keys"},
		{"Issuer", cfg.Issuer, "https://kc.example/realm"},
		{"Audience", cfg.Audience, "cryptoscope-api"},
		{"RateLimitPerMinute", cfg.RateLimitPerMinute, 77},
		{"RateLimitBurst", cfg.RateLimitBurst, 11},
		{"CORSAllowedOrigins", cfg.CORSAllowedOrigins, []string{"https://a.example", "https://b.example"}},
		{"StreamTokenSecret", cfg.StreamTokenSecret, "stream-secret"},
		{"StreamTokenTTL", cfg.StreamTokenTTL, 90 * time.Second},
		{"InternalAuthToken", cfg.InternalAuthToken, "internal-secret"},
		{"OTLPEndpoint", cfg.OTLPEndpoint, "http://otel:4317"},
		{"OTLPNamespace", cfg.OTLPNamespace, "ns"},
	}
	for _, check := range checks {
		if !reflect.DeepEqual(check.got, check.want) {
			t.Errorf("%s = %v, want %v", check.name, check.got, check.want)
		}
	}
}
