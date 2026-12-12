package main

import "testing"

func TestEnvironmentPrecedence(t *testing.T) {
	t.Setenv("CRYPTOSCOPE_ENV", "")
	t.Setenv("APP_ENV", "")
	t.Setenv("ENVIRONMENT", "")

	if got := environment(); got != "" {
		t.Fatalf("expected empty, got %q", got)
	}

	t.Setenv("ENVIRONMENT", "production")
	if got := environment(); got != "production" {
		t.Fatalf("expected production, got %q", got)
	}

	t.Setenv("APP_ENV", " staging ")
	if got := environment(); got != "staging" {
		t.Fatalf("expected the trimmed staging, got %q", got)
	}

	t.Setenv("CRYPTOSCOPE_ENV", "development")
	if got := environment(); got != "development" {
		t.Fatalf("expected development to win, got %q", got)
	}
}
