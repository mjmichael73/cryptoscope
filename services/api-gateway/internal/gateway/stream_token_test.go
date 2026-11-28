package gateway

import (
	"encoding/base64"
	"encoding/json"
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

	token, expiresAt, err := issuer.Issue("tenant-a", []string{"BTCUSDT", "ETHUSDT"}, "1m")
	if err != nil {
		t.Fatalf("issue: %v", err)
	}
	if !expiresAt.Equal(now.Add(time.Minute)) {
		t.Fatalf("expected expiry %v, got %v", now.Add(time.Minute), expiresAt)
	}

	claims, err := issuer.Verify(token, []string{"BTCUSDT", "ETHUSDT"}, "1m")
	if err != nil {
		t.Fatalf("verify: %v", err)
	}
	if claims.TenantID != "tenant-a" || claims.Interval != "1m" {
		t.Fatalf("unexpected claims: %+v", claims)
	}
	if len(claims.Symbols) != 2 || claims.Symbols[0] != "BTCUSDT" || claims.Symbols[1] != "ETHUSDT" {
		t.Fatalf("expected both symbols in the signed set, got %v", claims.Symbols)
	}
}

func TestStreamTokenVerifiesWithoutRequestedSeries(t *testing.T) {
	issuer := testTokenIssuer(t)
	token, _, err := issuer.Issue("tenant-a", []string{"BTCUSDT", "SOLUSDT"}, "5m")
	if err != nil {
		t.Fatalf("issue: %v", err)
	}
	claims, err := issuer.Verify(token, nil, "")
	if err != nil {
		t.Fatalf("verify: %v", err)
	}
	if len(claims.Symbols) != 2 || claims.Interval != "5m" {
		t.Fatalf("unexpected claims: %+v", claims)
	}
}

func TestStreamTokenAllowsARequestedSubset(t *testing.T) {
	issuer := testTokenIssuer(t)
	token, _, err := issuer.Issue("tenant-a", []string{"BTCUSDT", "ETHUSDT", "SOLUSDT"}, "1m")
	if err != nil {
		t.Fatalf("issue: %v", err)
	}

	// Narrowing to a subset the token signed is allowed.
	if _, err := issuer.Verify(token, []string{"ETHUSDT"}, "1m"); err != nil {
		t.Fatalf("expected a signed subset to verify: %v", err)
	}
	if _, err := issuer.Verify(token, []string{"BTCusdt", "SOLUSDT"}, "1m"); err != nil {
		t.Fatalf("expected case-insensitive symbols to verify: %v", err)
	}
}

func TestStreamTokenRejectsDifferentSeries(t *testing.T) {
	issuer := testTokenIssuer(t)
	token, _, err := issuer.Issue("tenant-a", []string{"BTCUSDT"}, "1m")
	if err != nil {
		t.Fatalf("issue: %v", err)
	}

	if _, err := issuer.Verify(token, []string{"ETHUSDT"}, "1m"); err == nil {
		t.Fatal("expected a token for BTCUSDT to be rejected for ETHUSDT")
	}
	if _, err := issuer.Verify(token, []string{"BTCUSDT", "ETHUSDT"}, "1m"); err == nil {
		t.Fatal("expected a symbol outside the signed set to be rejected")
	}
	if _, err := issuer.Verify(token, []string{"BTCUSDT"}, "5m"); err == nil {
		t.Fatal("expected a token for 1m to be rejected for 5m")
	}
}

func TestStreamTokenDeduplicatesSymbols(t *testing.T) {
	issuer := testTokenIssuer(t)
	token, _, err := issuer.Issue("tenant-a", []string{"btcusdt", " BTCUSDT ", "ETHUSDT"}, "1m")
	if err != nil {
		t.Fatalf("issue: %v", err)
	}
	claims, err := issuer.Verify(token, nil, "")
	if err != nil {
		t.Fatalf("verify: %v", err)
	}
	if len(claims.Symbols) != 2 {
		t.Fatalf("expected the set to be deduplicated, got %v", claims.Symbols)
	}
}

func TestStreamTokenRejectsEmptyAndOversizedSets(t *testing.T) {
	issuer := testTokenIssuer(t)

	if _, _, err := issuer.Issue("tenant-a", nil, "1m"); err == nil {
		t.Fatal("expected an empty symbol set to be rejected")
	}

	tooMany := make([]string, maxStreamSymbols+1)
	for i := range tooMany {
		tooMany[i] = "SYM" + string(rune('A'+i))
	}
	if _, _, err := issuer.Issue("tenant-a", tooMany, "1m"); err == nil {
		t.Fatal("expected an oversized symbol set to be rejected")
	}

	if _, _, err := issuer.Issue("tenant-a", tooMany[:maxStreamSymbols], "1m"); err != nil {
		t.Fatalf("expected the cap itself to be accepted: %v", err)
	}
}

func TestStreamTokenRejectsExpiredToken(t *testing.T) {
	issuer := testTokenIssuer(t)
	now := time.Unix(1_800_000_000, 0)
	issuer.now = func() time.Time { return now }
	token, _, err := issuer.Issue("tenant-a", []string{"BTCUSDT"}, "1m")
	if err != nil {
		t.Fatalf("issue: %v", err)
	}

	issuer.now = func() time.Time { return now.Add(time.Minute) }
	if _, err := issuer.Verify(token, []string{"BTCUSDT"}, "1m"); err == nil {
		t.Fatal("expected token to be rejected at its expiry")
	}
}

func TestStreamTokenRejectsAnOlderContractVersion(t *testing.T) {
	issuer := testTokenIssuer(t)
	// A correctly signed payload in the version-1 single-symbol shape must not
	// be reinterpreted as a version-2 set.
	payload, err := json.Marshal(map[string]any{
		"v":         1,
		"tenant_id": "tenant-a",
		"symbol":    "BTCUSDT",
		"interval":  "1m",
		"exp":       time.Now().Add(time.Minute).Unix(),
	})
	if err != nil {
		t.Fatalf("marshal: %v", err)
	}
	token := base64.RawURLEncoding.EncodeToString(payload) + "." +
		base64.RawURLEncoding.EncodeToString(issuer.sign(payload))

	if _, err := issuer.Verify(token, []string{"BTCUSDT"}, "1m"); err == nil {
		t.Fatal("expected a version-1 token to be rejected")
	}
}

func TestStreamTokenRejectsTampering(t *testing.T) {
	issuer := testTokenIssuer(t)
	token, _, err := issuer.Issue("tenant-a", []string{"BTCUSDT"}, "1m")
	if err != nil {
		t.Fatalf("issue: %v", err)
	}

	tests := map[string]string{
		"empty":        "",
		"garbage":      "not-a-token",
		"missing-sig":  strings.SplitN(token, ".", 2)[0],
		"tampered-sig": tamperSignature(token),
		"other-secret": mustTokenFrom(t, NewStreamTokenIssuer("another-secret-value", time.Minute, slog.New(slog.NewTextHandler(&strings.Builder{}, nil))), "tenant-a", []string{"BTCUSDT"}, "1m"),
		"other-tenant": mustTokenFrom(t, issuer, "tenant-b", []string{"BTCUSDT"}, "1m"),
	}
	for name, candidate := range tests {
		t.Run(name, func(t *testing.T) {
			if name == "other-tenant" {
				// A token for another tenant is valid, but must never resolve
				// to the tenant that did not request it.
				claims, err := issuer.Verify(candidate, []string{"BTCUSDT"}, "1m")
				if err != nil {
					t.Fatalf("verify: %v", err)
				}
				if claims.TenantID != "tenant-b" {
					t.Fatalf("expected tenant-b, got %s", claims.TenantID)
				}
				return
			}
			if _, err := issuer.Verify(candidate, []string{"BTCUSDT"}, "1m"); err == nil {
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
	token, _, err := issuer.Issue("tenant-a", []string{"BTCUSDT"}, "1m")
	if err != nil {
		t.Fatalf("issue: %v", err)
	}
	if _, err := issuer.Verify(token, []string{"BTCUSDT"}, "1m"); err != nil {
		t.Fatalf("verify with generated key: %v", err)
	}
}

func mustTokenFrom(t *testing.T, issuer *StreamTokenIssuer, tenantID string, symbols []string, interval string) string {
	t.Helper()
	token, _, err := issuer.Issue(tenantID, symbols, interval)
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
