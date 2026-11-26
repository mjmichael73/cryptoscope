package gateway

import (
	"log/slog"
	"strings"
	"testing"
	"time"
)

func testTokenIssuer(t *testing.T) *StreamTokenIssuer {
	t.Helper()
	logger := slog.New(slog.NewTextHandler(&strings.Builder{}, &slog.HandlerOptions{Level: slog.LevelError}))
	return NewStreamTokenIssuer("test-stream-token-secret", time.Minute, logger)
}

func TestStreamTokenRoundTrip(t *testing.T) {
	issuer := testTokenIssuer(t)
	now := time.Unix(1_800_000_000, 0)
	issuer.now = func() time.Time { return now }

	token, expiresAt, err := issuer.Issue("tenant-a", "BTCUSDT", "1m")
	if err != nil {
		t.Fatalf("issue: %v", err)
	}
	if !expiresAt.Equal(now.Add(time.Minute)) {
		t.Fatalf("expected expiry %v, got %v", now.Add(time.Minute), expiresAt)
	}

	claims, err := issuer.Verify(token, "BTCUSDT", "1m")
	if err != nil {
		t.Fatalf("verify: %v", err)
	}
	if claims.TenantID != "tenant-a" || claims.Symbol != "BTCUSDT" || claims.Interval != "1m" {
		t.Fatalf("unexpected claims: %+v", claims)
	}
}

func TestStreamTokenVerifiesWithoutRequestedSeries(t *testing.T) {
	issuer := testTokenIssuer(t)
	token, _, err := issuer.Issue("tenant-a", "BTCUSDT", "5m")
	if err != nil {
		t.Fatalf("issue: %v", err)
	}
	claims, err := issuer.Verify(token, "", "")
	if err != nil {
		t.Fatalf("verify: %v", err)
	}
	if claims.Symbol != "BTCUSDT" || claims.Interval != "5m" {
		t.Fatalf("unexpected claims: %+v", claims)
	}
}

func TestStreamTokenRejectsDifferentSeries(t *testing.T) {
	issuer := testTokenIssuer(t)
	token, _, err := issuer.Issue("tenant-a", "BTCUSDT", "1m")
	if err != nil {
		t.Fatalf("issue: %v", err)
	}

	if _, err := issuer.Verify(token, "ETHUSDT", "1m"); err == nil {
		t.Fatal("expected a token for BTCUSDT to be rejected for ETHUSDT")
	}
	if _, err := issuer.Verify(token, "BTCUSDT", "5m"); err == nil {
		t.Fatal("expected a token for 1m to be rejected for 5m")
	}
}

func TestStreamTokenRejectsExpiredToken(t *testing.T) {
	issuer := testTokenIssuer(t)
	now := time.Unix(1_800_000_000, 0)
	issuer.now = func() time.Time { return now }
	token, _, err := issuer.Issue("tenant-a", "BTCUSDT", "1m")
	if err != nil {
		t.Fatalf("issue: %v", err)
	}

	issuer.now = func() time.Time { return now.Add(time.Minute) }
	if _, err := issuer.Verify(token, "BTCUSDT", "1m"); err == nil {
		t.Fatal("expected token to be rejected at its expiry")
	}
}

func TestStreamTokenRejectsTampering(t *testing.T) {
	issuer := testTokenIssuer(t)
	token, _, err := issuer.Issue("tenant-a", "BTCUSDT", "1m")
	if err != nil {
		t.Fatalf("issue: %v", err)
	}

	tests := map[string]string{
		"empty":        "",
		"garbage":      "not-a-token",
		"missing-sig":  strings.SplitN(token, ".", 2)[0],
		"tampered-sig": tamperSignature(token),
		"other-secret": mustTokenFrom(t, NewStreamTokenIssuer("another-secret-value", time.Minute, slog.New(slog.NewTextHandler(&strings.Builder{}, nil))), "tenant-a", "BTCUSDT", "1m"),
		"other-tenant": mustTokenFrom(t, issuer, "tenant-b", "BTCUSDT", "1m"),
	}
	for name, candidate := range tests {
		t.Run(name, func(t *testing.T) {
			if name == "other-tenant" {
				// A token for another tenant is valid, but must never resolve
				// to the tenant that did not request it.
				claims, err := issuer.Verify(candidate, "BTCUSDT", "1m")
				if err != nil {
					t.Fatalf("verify: %v", err)
				}
				if claims.TenantID != "tenant-b" {
					t.Fatalf("expected tenant-b, got %s", claims.TenantID)
				}
				return
			}
			if _, err := issuer.Verify(candidate, "BTCUSDT", "1m"); err == nil {
				t.Fatalf("expected %q to be rejected", name)
			}
		})
	}
}

func TestNewStreamTokenIssuerGeneratesKeyWhenUnset(t *testing.T) {
	logger := slog.New(slog.NewTextHandler(&strings.Builder{}, nil))
	issuer := NewStreamTokenIssuer("", 0, logger)
	if issuer.TTL() != time.Minute {
		t.Fatalf("expected default one-minute TTL, got %v", issuer.TTL())
	}
	token, _, err := issuer.Issue("tenant-a", "BTCUSDT", "1m")
	if err != nil {
		t.Fatalf("issue: %v", err)
	}
	if _, err := issuer.Verify(token, "BTCUSDT", "1m"); err != nil {
		t.Fatalf("verify with generated key: %v", err)
	}
}

func mustTokenFrom(t *testing.T, issuer *StreamTokenIssuer, tenantID, symbol, interval string) string {
	t.Helper()
	token, _, err := issuer.Issue(tenantID, symbol, interval)
	if err != nil {
		t.Fatalf("issue: %v", err)
	}
	return token
}

func tamperSignature(token string) string {
	sep := strings.Index(token, ".")
	b := []byte(token)
	if b[sep+1] == 'A' {
		b[sep+1] = 'B'
	} else {
		b[sep+1] = 'A'
	}
	return string(b)
}
