package config

import (
	"os"
	"path/filepath"
	"regexp"
	"runtime"
	"testing"
)

func TestLoadDefaults(t *testing.T) {
	cfg := Load()
	if cfg.LogLevel != "info" {
		t.Fatalf("expected info, got %s", cfg.LogLevel)
	}
	if len(cfg.KafkaBrokers) == 0 {
		t.Fatal("expected kafka brokers")
	}
	if len(cfg.Intervals) == 0 {
		t.Fatal("expected intervals")
	}
}

func TestLoadFromEnv(t *testing.T) {
	os.Setenv("LOG_LEVEL", "debug")
	os.Setenv("KAFKA_BROKERS", "broker1:9092,broker2:9092")
	os.Setenv("PROCESSOR_INTERVALS", "1m,5m,1h,1d")
	os.Setenv("TENANT_ID", "11111111-2222-3333-4444-555555555555")
	defer func() {
		os.Unsetenv("LOG_LEVEL")
		os.Unsetenv("KAFKA_BROKERS")
		os.Unsetenv("PROCESSOR_INTERVALS")
		os.Unsetenv("TENANT_ID")
	}()

	cfg := Load()
	if cfg.LogLevel != "debug" {
		t.Fatalf("expected debug, got %s", cfg.LogLevel)
	}
	if cfg.TenantID != "11111111-2222-3333-4444-555555555555" {
		t.Fatalf("expected the configured tenant, got %s", cfg.TenantID)
	}
	if len(cfg.KafkaBrokers) != 2 {
		t.Fatalf("expected 2 brokers, got %d", len(cfg.KafkaBrokers))
	}
	if len(cfg.Intervals) != 4 || cfg.Intervals[3] != "1d" {
		t.Fatalf("expected the configured intervals, got %v", cfg.Intervals)
	}
}

func TestValidateAcceptsAValidConfiguration(t *testing.T) {
	cfg := Config{
		TenantID:  "11111111-2222-3333-4444-555555555555",
		Intervals: []string{"1m", "5m", "1h", "1d"},
	}
	if err := cfg.Validate(); err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
}

func TestValidateRejectsANonUUIDTenant(t *testing.T) {
	cfg := Config{TenantID: "prod-tenant", Intervals: []string{"1m"}}
	if err := cfg.Validate(); err == nil {
		t.Fatal("expected a non-UUID TENANT_ID to be rejected")
	}
}

func TestValidateRejectsAnEmptyIntervalList(t *testing.T) {
	cfg := Config{TenantID: "11111111-2222-3333-4444-555555555555"}
	if err := cfg.Validate(); err == nil {
		t.Fatal("expected an empty interval list to be rejected")
	}
}

func TestValidateRejectsAnUnsupportedInterval(t *testing.T) {
	cfg := Config{
		TenantID:  "11111111-2222-3333-4444-555555555555",
		Intervals: []string{"15m"},
	}
	if err := cfg.Validate(); err == nil {
		t.Fatal("expected an unsupported interval to be rejected")
	}
}

// TestDeploymentFilesSetTheIntervalsEnvVar is a configuration-contract test:
// the processor reads PROCESSOR_INTERVALS, so every checked-in deployment file
// must set that exact name. A mismatch silently falls back to the defaults and
// drops intervals such as 1d.
func TestDeploymentFilesSetTheIntervalsEnvVar(t *testing.T) {
	root := repositoryRoot(t)
	cases := []struct {
		path string
		re   *regexp.Regexp
	}{
		{"docker-compose.yml", regexp.MustCompile(`(?m)^\s+` + intervalsEnvVar + `:\s*\S+`)},
		{"docker-compose.prod.yml", regexp.MustCompile(`(?m)^\s+` + intervalsEnvVar + `:\s*\S+`)},
		{"deploy/k8s/base/stream-processor.yaml", regexp.MustCompile(`(?m)^\s+- name: ` + intervalsEnvVar + `$`)},
		{".env.example", regexp.MustCompile(`(?m)^` + intervalsEnvVar + `=\S+`)},
	}
	for _, tc := range cases {
		data, err := os.ReadFile(filepath.Join(root, tc.path))
		if err != nil {
			t.Fatalf("read %s: %v", tc.path, err)
		}
		if !tc.re.Match(data) {
			t.Errorf("%s does not set %s; the stream processor reads that name", tc.path, intervalsEnvVar)
		}
	}
}

func repositoryRoot(t *testing.T) string {
	t.Helper()
	_, file, _, ok := runtime.Caller(0)
	if !ok {
		t.Fatal("cannot locate the test source")
	}
	return filepath.Clean(filepath.Join(filepath.Dir(file), "..", "..", "..", ".."))
}
