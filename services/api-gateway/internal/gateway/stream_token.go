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
// revised without accepting tokens minted for an older contract.
const streamTokenVersion = 1

var (
	errStreamTokenMalformed = errors.New("stream token is malformed")
	errStreamTokenSignature = errors.New("stream token signature does not match")
	errStreamTokenExpired   = errors.New("stream token has expired")
	errStreamTokenSeries    = errors.New("stream token was issued for a different series")
)

// streamTokenClaims is the signed, tenant-bound stream request contract. A
// token authorizes exactly one tenant, symbol, and interval until it expires.
type streamTokenClaims struct {
	Version   int    `json:"v"`
	TenantID  string `json:"tenant_id"`
	Symbol    string `json:"symbol"`
	Interval  string `json:"interval"`
	ExpiresAt int64  `json:"exp"`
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

// Issue returns a signed token for the given tenant and series, plus its
// expiry time.
func (i *StreamTokenIssuer) Issue(tenantID, symbol, interval string) (string, time.Time, error) {
	if strings.TrimSpace(tenantID) == "" {
		return "", time.Time{}, errors.New("tenant ID is required to issue a stream token")
	}
	expiresAt := i.now().Add(i.ttl)
	payload, err := json.Marshal(streamTokenClaims{
		Version:   streamTokenVersion,
		TenantID:  tenantID,
		Symbol:    symbol,
		Interval:  interval,
		ExpiresAt: expiresAt.Unix(),
	})
	if err != nil {
		return "", time.Time{}, fmt.Errorf("marshal stream token: %w", err)
	}
	return encodeSegment(payload) + "." + encodeSegment(i.sign(payload)), expiresAt, nil
}

// Verify checks the signature, expiry, and - when a requested series is
// supplied - that the token was issued for that exact series. The tenant is
// always taken from the token, never from caller-supplied request state.
func (i *StreamTokenIssuer) Verify(raw, symbol, interval string) (streamTokenClaims, error) {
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
	if !i.now().Before(time.Unix(claims.ExpiresAt, 0)) {
		return claims, errStreamTokenExpired
	}
	if symbol != "" && !strings.EqualFold(symbol, claims.Symbol) {
		return claims, errStreamTokenSeries
	}
	if interval != "" && !strings.EqualFold(interval, claims.Interval) {
		return claims, errStreamTokenSeries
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
