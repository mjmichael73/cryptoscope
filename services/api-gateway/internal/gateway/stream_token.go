package gateway

import (
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"strings"
	"time"
)

// streamTokenVersion is included in the signed payload so the format can be
// revised without accepting tokens minted for an older contract. Version 2
// carries a bounded symbol set; version 1 tokens bound a single symbol and are
// rejected rather than reinterpreted.
const streamTokenVersion = 2

// maxStreamSymbols bounds the series one token and one connection may carry.
// The hub polls every distinct series it has subscribers for, so an unbounded
// set would let one client multiply backend load.
const maxStreamSymbols = 20

var (
	errStreamTokenMalformed = errors.New("stream token is malformed")
	errStreamTokenSignature = errors.New("stream token signature does not match")
	errStreamTokenExpired   = errors.New("stream token has expired")
	errStreamTokenSeries    = errors.New("stream token was issued for a different series")
	errStreamTokenSymbols   = errors.New("stream token symbol set must hold 1 to 20 symbols")
)

// streamTokenClaims is the signed, tenant-bound stream request contract. A
// token authorizes one tenant, one interval, and a bounded set of symbols until
// it expires.
type streamTokenClaims struct {
	Version   int      `json:"v"`
	TenantID  string   `json:"tenant_id"`
	Symbols   []string `json:"symbols"`
	Interval  string   `json:"interval"`
	ExpiresAt int64    `json:"exp"`
}

// allows reports whether symbol is part of the signed set. The comparison is
// case-insensitive because requests and tokens are both normalized to
// uppercase before they get here.
func (c streamTokenClaims) allows(symbol string) bool {
	for _, signed := range c.Symbols {
		if strings.EqualFold(signed, symbol) {
			return true
		}
	}
	return false
}

// StreamTokenIssuer mints and verifies HMAC-SHA256 stream tokens. Browser
// EventSource connections cannot attach an Authorization header, so the client
// exchanges its bearer token for one of these short-lived tokens and passes it
// in the stream query string instead.
type StreamTokenIssuer struct {
	secret []byte
	ttl    time.Duration
	now    func() time.Time
}

func NewStreamTokenIssuer(secret string, ttl time.Duration, logger *slog.Logger) *StreamTokenIssuer {
	key := []byte(strings.TrimSpace(secret))
	if len(key) < 16 {
		key = make([]byte, 32)
		if _, err := rand.Read(key); err != nil {
			// crypto/rand failure means the process cannot produce secure
			// tokens; failing at startup is safer than issuing guessable ones.
			panic(fmt.Errorf("generate stream token secret: %w", err))
		}
		logger.Warn("STREAM_TOKEN_SECRET is unset or too short; using an instance-local key. Set a shared secret so every gateway replica can verify stream tokens")
	}
	if ttl <= 0 {
		ttl = time.Minute
	}
	return &StreamTokenIssuer{secret: key, ttl: ttl, now: time.Now}
}

// TTL reports the lifetime of newly issued tokens.
func (i *StreamTokenIssuer) TTL() time.Duration {
	return i.ttl
}

// Issue returns a signed token for the given tenant, symbol set, and interval,
// plus its expiry time. The set is deduplicated and bounded so the token itself
// cannot describe more series than a connection may carry.
func (i *StreamTokenIssuer) Issue(tenantID string, symbols []string, interval string) (string, time.Time, error) {
	if strings.TrimSpace(tenantID) == "" {
		return "", time.Time{}, errors.New("tenant ID is required to issue a stream token")
	}
	bounded, err := boundedSymbols(symbols)
	if err != nil {
		return "", time.Time{}, err
	}

	expiresAt := i.now().Add(i.ttl)
	payload, err := json.Marshal(streamTokenClaims{
		Version:   streamTokenVersion,
		TenantID:  tenantID,
		Symbols:   bounded,
		Interval:  interval,
		ExpiresAt: expiresAt.Unix(),
	})
	if err != nil {
		return "", time.Time{}, fmt.Errorf("marshal stream token: %w", err)
	}
	return encodeSegment(payload) + "." + encodeSegment(i.sign(payload)), expiresAt, nil
}

// Verify checks the signature and expiry, and - when requested symbols or an
// interval are supplied - that the token was issued for them. Every requested
// symbol must be in the signed set, so a connection cannot widen its own scope.
// The tenant is always taken from the token, never from caller-supplied request
// state.
func (i *StreamTokenIssuer) Verify(raw string, symbols []string, interval string) (streamTokenClaims, error) {
	var claims streamTokenClaims

	payloadSegment, signatureSegment, ok := strings.Cut(raw, ".")
	if !ok || payloadSegment == "" || signatureSegment == "" {
		return claims, errStreamTokenMalformed
	}
	payload, err := base64.RawURLEncoding.DecodeString(payloadSegment)
	if err != nil {
		return claims, errStreamTokenMalformed
	}
	signature, err := base64.RawURLEncoding.DecodeString(signatureSegment)
	if err != nil {
		return claims, errStreamTokenMalformed
	}
	if !hmac.Equal(signature, i.sign(payload)) {
		return claims, errStreamTokenSignature
	}
	if err := json.Unmarshal(payload, &claims); err != nil {
		return claims, errStreamTokenMalformed
	}
	if claims.Version != streamTokenVersion || claims.TenantID == "" {
		return claims, errStreamTokenMalformed
	}
	if len(claims.Symbols) == 0 || len(claims.Symbols) > maxStreamSymbols {
		return claims, errStreamTokenMalformed
	}
	if !i.now().Before(time.Unix(claims.ExpiresAt, 0)) {
		return claims, errStreamTokenExpired
	}
	if interval != "" && !strings.EqualFold(interval, claims.Interval) {
		return claims, errStreamTokenSeries
	}
	if len(symbols) > maxStreamSymbols {
		return claims, errStreamTokenSymbols
	}
	for _, symbol := range symbols {
		if !claims.allows(symbol) {
			return claims, errStreamTokenSeries
		}
	}
	return claims, nil
}

func (i *StreamTokenIssuer) sign(payload []byte) []byte {
	mac := hmac.New(sha256.New, i.secret)
	mac.Write(payload)
	return mac.Sum(nil)
}

func encodeSegment(b []byte) string {
	return base64.RawURLEncoding.EncodeToString(b)
}

// boundedSymbols normalizes a symbol set into the form the token signs:
// uppercase, trimmed, deduplicated while keeping order, and within
// maxStreamSymbols.
func boundedSymbols(symbols []string) ([]string, error) {
	seen := make(map[string]struct{}, len(symbols))
	bounded := make([]string, 0, len(symbols))
	for _, raw := range symbols {
		symbol := strings.ToUpper(strings.TrimSpace(raw))
		if symbol == "" {
			continue
		}
		if _, duplicate := seen[symbol]; duplicate {
			continue
		}
		seen[symbol] = struct{}{}
		bounded = append(bounded, symbol)
	}
	if len(bounded) == 0 || len(bounded) > maxStreamSymbols {
		return nil, errStreamTokenSymbols
	}
	return bounded, nil
}
