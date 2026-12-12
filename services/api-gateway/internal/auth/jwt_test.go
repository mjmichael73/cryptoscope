package auth

import (
	"context"
	"crypto/rand"
	"crypto/rsa"
	"encoding/base64"
	"encoding/json"
	"math/big"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/golang-jwt/jwt/v5"
	"github.com/mojimich2015/cryptoscope/libs/go/tenant"
)

func TestExtractTenantIDFromClaims(t *testing.T) {
	claims := jwt.MapClaims{"tenant_id": "tenant-1"}
	if got := ExtractTenantID(&claims); got != "tenant-1" {
		t.Fatalf("expected tenant-1, got %s", got)
	}
}

func TestExtractTenantIDDoesNotUseSubjectAsTenant(t *testing.T) {
	claims := jwt.MapClaims{"sub": "user-1"}
	if got := ExtractTenantID(&claims); got != "" {
		t.Fatalf("expected no tenant id, got %s", got)
	}
}

func TestExtractTenantIDEmptyWhenMissing(t *testing.T) {
	claims := jwt.MapClaims{}
	if got := ExtractTenantID(&claims); got != "" {
		t.Fatalf("expected empty, got %s", got)
	}
}

func TestExtractTenantSlugFromClaims(t *testing.T) {
	claims := jwt.MapClaims{"tenant_slug": "acme-corp"}
	if got := ExtractTenantSlug(&claims); got != "acme-corp" {
		t.Fatalf("expected acme-corp, got %s", got)
	}
}

func TestExtractTenantSlugFallsBackToPreferredUsername(t *testing.T) {
	claims := jwt.MapClaims{"preferred_username": "acme"}
	if got := ExtractTenantSlug(&claims); got != "acme" {
		t.Fatalf("expected acme, got %s", got)
	}
}

func TestWithClaimsAndClaimsFromRoundTrip(t *testing.T) {
	claims := jwt.MapClaims{"tenant_id": "t1"}
	ctx := WithClaims(context.Background(), &claims)
	got, ok := ClaimsFrom(ctx)
	if !ok {
		t.Fatal("expected claims in context")
	}
	if (*got)["tenant_id"] != "t1" {
		t.Fatalf("expected t1, got %v", *got)
	}
}

func TestClaimsFromMissing(t *testing.T) {
	_, ok := ClaimsFrom(context.Background())
	if ok {
		t.Fatal("expected no claims from bare context")
	}
}

func TestAuthMiddlewareRejectsMissingHeader(t *testing.T) {
	ks := NewKeyStore("http://example.com/jwks", "issuer", "audience")
	handler := AuthMiddleware(ks)(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusOK)
	}))
	req := httptest.NewRequest(http.MethodGet, "/", nil)
	w := httptest.NewRecorder()
	handler.ServeHTTP(w, req)
	if w.Code != http.StatusUnauthorized {
		t.Fatalf("expected 401, got %d", w.Code)
	}
}

func TestAuthMiddlewareRejectsBadFormat(t *testing.T) {
	ks := NewKeyStore("http://example.com/jwks", "issuer", "audience")
	handler := AuthMiddleware(ks)(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusOK)
	}))
	req := httptest.NewRequest(http.MethodGet, "/", nil)
	req.Header.Set("Authorization", "NotBearer token123")
	w := httptest.NewRecorder()
	handler.ServeHTTP(w, req)
	if w.Code != http.StatusUnauthorized {
		t.Fatalf("expected 401, got %d", w.Code)
	}
}

func TestAuthMiddlewareRejectsInvalidToken(t *testing.T) {
	ks := NewKeyStore("http://example.com/jwks", "issuer", "audience")
	handler := AuthMiddleware(ks)(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusOK)
	}))
	req := httptest.NewRequest(http.MethodGet, "/", nil)
	req.Header.Set("Authorization", "Bearer invalid-token")
	w := httptest.NewRecorder()
	handler.ServeHTTP(w, req)
	if w.Code != http.StatusUnauthorized {
		t.Fatalf("expected 401, got %d", w.Code)
	}
}

func TestNewKeyStoreInitializesEmptyKeys(t *testing.T) {
	ks := NewKeyStore("http://example.com/jwks", "issuer", "audience")
	if ks == nil {
		t.Fatal("expected non-nil keystore")
	}
}

func TestValidateRequiresTenantIDAndChecksKeycloakClaims(t *testing.T) {
	privateKey, err := rsa.GenerateKey(rand.Reader, 2048)
	if err != nil {
		t.Fatal(err)
	}
	encode := func(n *big.Int) string { return base64.RawURLEncoding.EncodeToString(n.Bytes()) }
	publicE := big.NewInt(int64(privateKey.PublicKey.E)).Bytes()
	encodeE := base64.RawURLEncoding.EncodeToString(publicE)
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_ = json.NewEncoder(w).Encode(JWKS{Keys: []JWK{{KID: "key-1", KTY: "RSA", ALG: "RS256", N: encode(privateKey.PublicKey.N), E: encodeE}}})
	}))
	defer server.Close()
	ks := NewKeyStore(server.URL, "https://issuer.example/realm", "cryptoscope-api")
	tokenFor := func(claims jwt.MapClaims) string {
		t.Helper()
		token := jwt.NewWithClaims(jwt.SigningMethodRS256, claims)
		token.Header["kid"] = "key-1"
		signed, err := token.SignedString(privateKey)
		if err != nil {
			t.Fatal(err)
		}
		return signed
	}
	base := jwt.MapClaims{"iss": "https://issuer.example/realm", "aud": "cryptoscope-api", "exp": time.Now().Add(time.Minute).Unix()}
	withTenant := jwt.MapClaims{"iss": base["iss"], "aud": base["aud"], "exp": base["exp"], "tenant_id": "tenant-1"}
	claims, err := ks.Validate(context.Background(), tokenFor(withTenant))
	if err != nil {
		t.Fatalf("valid token rejected: %v", err)
	}
	if got := ExtractTenantID(claims); got != "tenant-1" {
		t.Fatalf("expected tenant-1, got %q", got)
	}

	withoutTenant := jwt.MapClaims{"iss": base["iss"], "aud": base["aud"], "exp": base["exp"], "sub": "user-1"}
	if _, err := ks.Validate(context.Background(), tokenFor(withoutTenant)); err == nil {
		t.Fatal("expected token without tenant_id to be rejected")
	}
	wrongIssuer := jwt.MapClaims{"iss": "https://wrong.example", "aud": base["aud"], "exp": base["exp"], "tenant_id": "tenant-1"}
	if _, err := ks.Validate(context.Background(), tokenFor(wrongIssuer)); err == nil {
		t.Fatal("expected token with wrong issuer to be rejected")
	}
}

func TestRefreshRejectsJWKSWithoutUsableKeys(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write([]byte(`{"keys":[]}`))
	}))
	defer server.Close()
	ks := NewKeyStore(server.URL, "https://issuer.example/realm", "cryptoscope-api")
	if err := ks.Refresh(context.Background()); err == nil {
		t.Fatal("expected empty JWKS to be rejected")
	}
}

// --- JWKS cache, key resolution, and validation edges ------------------------

const (
	testIssuer   = "https://issuer.example/realm"
	testAudience = "cryptoscope-api"
)

func newTestKeyStore(t *testing.T) (*CachingKeyStore, *rsa.PrivateKey, *int) {
	t.Helper()
	privateKey, err := rsa.GenerateKey(rand.Reader, 2048)
	if err != nil {
		t.Fatal(err)
	}
	encode := func(n *big.Int) string { return base64.RawURLEncoding.EncodeToString(n.Bytes()) }
	hits := 0
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		hits++
		_ = json.NewEncoder(w).Encode(JWKS{Keys: []JWK{{
			KID: "key-1",
			KTY: "RSA",
			ALG: "RS256",
			N:   encode(privateKey.PublicKey.N),
			E:   base64.RawURLEncoding.EncodeToString(big.NewInt(int64(privateKey.PublicKey.E)).Bytes()),
		}}})
	}))
	t.Cleanup(server.Close)
	return NewKeyStore(server.URL, testIssuer, testAudience), privateKey, &hits
}

func signToken(t *testing.T, key *rsa.PrivateKey, kid string, claims jwt.MapClaims) string {
	t.Helper()
	token := jwt.NewWithClaims(jwt.SigningMethodRS256, claims)
	token.Header["kid"] = kid
	signed, err := token.SignedString(key)
	if err != nil {
		t.Fatal(err)
	}
	return signed
}

func validClaims() jwt.MapClaims {
	return jwt.MapClaims{
		"iss":       testIssuer,
		"aud":       testAudience,
		"exp":       time.Now().Add(time.Minute).Unix(),
		"tenant_id": "tenant-1",
	}
}

func TestRefreshCachesKeysForKeyFunc(t *testing.T) {
	ks, key, hits := newTestKeyStore(t)
	if err := ks.Refresh(context.Background()); err != nil {
		t.Fatal(err)
	}

	got, err := ks.KeyFunc(context.Background())(&jwt.Token{
		Method: jwt.SigningMethodRS256,
		Header: map[string]any{"kid": "key-1"},
	})
	if err != nil {
		t.Fatal(err)
	}
	if got.(*rsa.PublicKey).N.Cmp(key.PublicKey.N) != 0 {
		t.Fatal("resolved the wrong key")
	}
	if *hits != 1 {
		t.Fatalf("expected one JWKS fetch, got %d", *hits)
	}
}

func TestKeyFuncRefreshesForAnUnknownKid(t *testing.T) {
	ks, _, hits := newTestKeyStore(t)

	_, err := ks.KeyFunc(context.Background())(&jwt.Token{
		Method: jwt.SigningMethodRS256,
		Header: map[string]any{"kid": "key-1"},
	})
	if err != nil {
		t.Fatal(err)
	}
	if *hits != 1 {
		t.Fatalf("expected one refresh, got %d", *hits)
	}
}

func TestKeyFuncReportsAKidStillMissingAfterRefresh(t *testing.T) {
	ks, _, _ := newTestKeyStore(t)

	_, err := ks.KeyFunc(context.Background())(&jwt.Token{
		Method: jwt.SigningMethodRS256,
		Header: map[string]any{"kid": "other-key"},
	})
	if err == nil {
		t.Fatal("expected an error for a kid missing from the JWKS")
	}
}

func TestKeyFuncFailsWhenRefreshFails(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusInternalServerError)
	}))
	defer server.Close()
	ks := NewKeyStore(server.URL, testIssuer, testAudience)

	_, err := ks.KeyFunc(context.Background())(&jwt.Token{
		Method: jwt.SigningMethodRS256,
		Header: map[string]any{"kid": "key-1"},
	})
	if err == nil {
		t.Fatal("expected the refresh failure to surface")
	}
}

func TestKeyFuncRejectsWrongMethodAndMissingKid(t *testing.T) {
	ks := NewKeyStore("http://example.com/jwks", testIssuer, testAudience)
	keyFunc := ks.KeyFunc(context.Background())

	if _, err := keyFunc(&jwt.Token{Method: jwt.SigningMethodHS256, Header: map[string]any{"kid": "k"}}); err == nil {
		t.Fatal("expected the wrong signing method to be rejected")
	}
	if _, err := keyFunc(&jwt.Token{Method: jwt.SigningMethodRS256, Header: map[string]any{}}); err == nil {
		t.Fatal("expected a missing kid to be rejected")
	}
}

func TestRefreshSkipsUnusableKeys(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_ = json.NewEncoder(w).Encode(JWKS{Keys: []JWK{
			{KID: "", KTY: "RSA", N: "AQAB", E: "AQAB"},
			{KID: "ec-key", KTY: "EC", N: "AQAB", E: "AQAB"},
			{KID: "bad-alg", KTY: "RSA", ALG: "HS256", N: "AQAB", E: "AQAB"},
			{KID: "bad-n", KTY: "RSA", N: "!!!", E: "AQAB"},
		}})
	}))
	defer server.Close()
	ks := NewKeyStore(server.URL, testIssuer, testAudience)

	if err := ks.Refresh(context.Background()); err == nil {
		t.Fatal("expected no usable keys to be an error")
	}
}

func TestRefreshReportsDecodeAndTransportErrors(t *testing.T) {
	badJSON := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write([]byte("not-json"))
	}))
	defer badJSON.Close()
	if err := NewKeyStore(badJSON.URL, testIssuer, testAudience).Refresh(context.Background()); err == nil {
		t.Fatal("expected a decode error")
	}

	if err := NewKeyStore("http://127.0.0.1:1/jwks", testIssuer, testAudience).Refresh(context.Background()); err == nil {
		t.Fatal("expected a transport error")
	}

	badURL := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {}))
	defer badURL.Close()
	if err := NewKeyStore(badURL.URL, testIssuer, testAudience).Refresh(context.Background()); err == nil {
		t.Fatal("expected an empty JWKS to be rejected")
	}
}

func TestDecodeRSAPublicKeyRejectsBadBase64(t *testing.T) {
	if _, err := decodeRSAPublicKey("!!!", "AQAB"); err == nil {
		t.Fatal("expected a bad modulus to be rejected")
	}
	if _, err := decodeRSAPublicKey("AQAB", "!!!"); err == nil {
		t.Fatal("expected a bad exponent to be rejected")
	}
}

func TestDecodeRSAPublicKeyPadsShortExponents(t *testing.T) {
	short, err := decodeRSAPublicKey("AQAB", base64.RawURLEncoding.EncodeToString([]byte{3}))
	if err != nil || short.E != 3 {
		t.Fatalf("expected exponent 3, got %v (%v)", short, err)
	}
	long, err := decodeRSAPublicKey("AQAB", base64.RawURLEncoding.EncodeToString([]byte{0, 0, 0, 0, 0, 1, 0, 1}))
	if err != nil || long.E != 65537 {
		t.Fatalf("expected exponent 65537, got %v (%v)", long, err)
	}
}

func TestValidateRejectsExpiredWrongAudienceAndWrongAlgorithm(t *testing.T) {
	ks, key, _ := newTestKeyStore(t)

	expired := validClaims()
	expired["exp"] = time.Now().Add(-time.Minute).Unix()
	if _, err := ks.Validate(context.Background(), signToken(t, key, "key-1", expired)); err == nil {
		t.Fatal("expected an expired token to be rejected")
	}

	wrongAudience := validClaims()
	wrongAudience["aud"] = "other-api"
	if _, err := ks.Validate(context.Background(), signToken(t, key, "key-1", wrongAudience)); err == nil {
		t.Fatal("expected a wrong audience to be rejected")
	}

	hs256, err := jwt.NewWithClaims(jwt.SigningMethodHS256, validClaims()).SignedString([]byte("secret"))
	if err != nil {
		t.Fatal(err)
	}
	if _, err := ks.Validate(context.Background(), hs256); err == nil {
		t.Fatal("expected HS256 to be rejected")
	}
}

func TestAuthMiddlewareAcceptsAValidTokenAndCopiesTenant(t *testing.T) {
	ks, key, _ := newTestKeyStore(t)
	var headers http.Header
	var tenantID string
	var inContext bool
	handler := AuthMiddleware(ks)(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		headers = r.Header.Clone()
		identity, err := tenant.FromContext(r.Context())
		inContext = err == nil
		tenantID = identity.ID
		w.WriteHeader(http.StatusOK)
	}))
	claims := validClaims()
	claims["tenant_slug"] = "acme"
	req := httptest.NewRequest(http.MethodGet, "/", nil)
	req.Header.Set("Authorization", "Bearer "+signToken(t, key, "key-1", claims))
	w := httptest.NewRecorder()

	handler.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", w.Code)
	}
	if headers.Get("X-Tenant-Id") != "tenant-1" || headers.Get("X-Tenant-Slug") != "acme" {
		t.Fatalf("tenant headers not copied: %v", headers)
	}
	if !inContext || tenantID != "tenant-1" {
		t.Fatalf("tenant context not set: %q %v", tenantID, inContext)
	}
}

func TestExtractHelpersHandleNilAndWrongTypes(t *testing.T) {
	if ExtractTenantID(nil) != "" || ExtractTenantSlug(nil) != "" || ExtractRealmRoles(nil) != nil {
		t.Fatal("nil claims must extract nothing")
	}

	claims := jwt.MapClaims{
		"tenant_id":          42,
		"tenant_slug":        1,
		"preferred_username": 2,
		"realm_access":       "nope",
	}
	if ExtractTenantID(&claims) != "" || ExtractTenantSlug(&claims) != "" {
		t.Fatal("non-string claims must extract nothing")
	}
	if ExtractRealmRoles(&claims) != nil {
		t.Fatal("a non-object realm_access must extract nothing")
	}

	roles := jwt.MapClaims{"realm_access": map[string]any{"roles": []any{"admin", "", 7}}}
	if got := ExtractRealmRoles(&roles); len(got) != 1 || got[0] != "admin" {
		t.Fatalf("unexpected roles: %v", got)
	}
	if !HasRealmRole(&roles, "admin") || HasRealmRole(&roles, "viewer") {
		t.Fatal("HasRealmRole did not match the extracted roles")
	}
}
