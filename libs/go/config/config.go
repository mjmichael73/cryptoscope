// Package config loads service configuration from environment variables.
//
// Configuration is intentionally read once at startup and passed explicitly to
// the components that need it. Reading the environment ad hoc from deep in the
// call stack tends to hide dependencies and makes tests awkward, so we avoid it.
package config

import (
	"fmt"
	"os"
	"strconv"
	"strings"
	"time"
)

// GetenvSecret reads a secret from the file named by <key>_FILE when set,
// otherwise it uses the environment variable and fallback. This lets Vault
// Agent or an orchestrator mount secrets without exposing them in env vars.
func GetenvSecret(key, fallback string) string {
	value, found, err := ReadSecret(key)
	if err != nil {
		panic(err)
	}
	if IsProduction() && !found {
		panic(fmt.Errorf("%s_FILE is required in production", key))
	}
	if found {
		return value
	}
	return Getenv(key, fallback)
}

// IsProduction reports whether CRYPTOSCOPE_ENV names the production
// environment, ignoring surrounding whitespace and letter case.
func IsProduction() bool {
	return strings.EqualFold(strings.TrimSpace(os.Getenv("CRYPTOSCOPE_ENV")), "production")
}

// ReadSecret reads the secret stored in the file named by <key>_FILE. found is
// false when that variable is unset; an unreadable or empty file is an error.
// The trailing newline a mounted secret usually carries is trimmed.
func ReadSecret(key string) (value string, found bool, err error) {
	path := strings.TrimSpace(os.Getenv(key + "_FILE"))
	if path == "" {
		return "", false, nil
	}
	b, err := os.ReadFile(path)
	if err != nil {
		return "", true, fmt.Errorf("read secret file for %s: %w", key, err)
	}
	value = strings.TrimRight(string(b), "\r\n")
	if value == "" {
		return "", true, fmt.Errorf("secret file for %s is empty", key)
	}
	return value, true, nil
}

// Getenv returns the value for key or the provided fallback when it is unset.
func Getenv(key, fallback string) string {
	if v, ok := os.LookupEnv(key); ok && v != "" {
		return v
	}
	return fallback
}

// GetenvInt reads an integer environment variable with a fallback.
func GetenvInt(key string, fallback int) int {
	if v, ok := os.LookupEnv(key); ok && v != "" {
		if n, err := strconv.Atoi(v); err == nil {
			return n
		}
	}
	return fallback
}

// GetenvDuration reads a duration expressed in seconds with a fallback.
func GetenvDuration(key string, fallbackSeconds int) time.Duration {
	return time.Duration(GetenvInt(key, fallbackSeconds)) * time.Second
}

// GetenvList reads a comma separated list, trimming whitespace and skipping
// empty entries.
func GetenvList(key string, fallback []string) []string {
	raw, ok := os.LookupEnv(key)
	if !ok || strings.TrimSpace(raw) == "" {
		return fallback
	}
	parts := strings.Split(raw, ",")
	out := make([]string, 0, len(parts))
	for _, p := range parts {
		if trimmed := strings.TrimSpace(p); trimmed != "" {
			out = append(out, trimmed)
		}
	}
	return out
}

// MustGetenv returns the value for key or an error when it is missing. Use it
// for values that have no safe default, such as connection strings.
func MustGetenv(key string) (string, error) {
	if v, ok := os.LookupEnv(key); ok && v != "" {
		return v, nil
	}
	return "", fmt.Errorf("required environment variable %q is not set", key)
}
