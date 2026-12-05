package gateway

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"log/slog"
	"net/http"
	"time"

	"github.com/mojimich2015/cryptoscope/services/api-gateway/internal/auth"
)

// maxBackfillBars is the default rolling history (480) plus the worker's
// boundary candle. The alert service narrows requests to its configured size.
const maxBackfillBars = 481

var backfillIntervalMillis = map[string]int64{
	"1m": 60_000,
	"5m": 300_000,
	"1h": 3_600_000,
	"1d": 86_400_000,
}

func maxBackfillDaysForInterval(interval string) int {
	intervalMs := backfillIntervalMillis[interval]
	if intervalMs == 0 {
		return 0
	}
	windowMs := int64(maxBackfillBars) * intervalMs
	return int((windowMs + 86_400_000 - 1) / 86_400_000)
}

// RequireRealmRole rejects requests whose validated token does not carry role.
// It expects AuthMiddleware to have placed claims in the request context.
func RequireRealmRole(role string, logger *slog.Logger) func(http.Handler) http.Handler {
	return func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			claims, ok := auth.ClaimsFrom(r.Context())
			if !ok || claims == nil {
				writeError(w, http.StatusUnauthorized, "authentication required")
				return
			}
			if !auth.HasRealmRole(claims, role) {
				logger.Warn("request rejected for missing role",
					slog.String("required_role", role),
					slog.String("path", r.URL.Path),
				)
				writeError(w, http.StatusForbidden, "admin role required")
				return
			}
			next.ServeHTTP(w, r)
		})
	}
}

type backfillRequest struct {
	Symbol   string `json:"symbol"`
	Interval string `json:"interval"`
	Days     int    `json:"days"`
	ToMs     int64  `json:"to_ms,omitempty"`
}

// backfillPriceHistory queues an asynchronous job on the alert service. The
// gateway validates the request and returns the alert service's 202 and job
// representation; fetching candles and writing history happen in the worker.
func (g *Gateway) backfillPriceHistory(w http.ResponseWriter, r *http.Request) {
	if g.alertBaseURL == "" {
		writeError(w, http.StatusServiceUnavailable, "alert service is not configured")
		return
	}

	var req backfillRequest
	decoder := json.NewDecoder(http.MaxBytesReader(w, r.Body, 64<<10))
	if err := decoder.Decode(&req); err != nil {
		writeError(w, http.StatusBadRequest, "invalid backfill request")
		return
	}

	symbol, ok := normalizeStreamSymbol(req.Symbol)
	if !ok {
		writeError(w, http.StatusBadRequest, "symbol must be 3-24 alphanumeric characters")
		return
	}
	interval, ok := normalizeStreamInterval(req.Interval)
	if !ok {
		writeError(w, http.StatusBadRequest, "interval must be one of 1m, 5m, 1h, 1d")
		return
	}
	if req.Days == 0 {
		req.Days = 7
		if maxDays := maxBackfillDaysForInterval(interval); req.Days > maxDays {
			req.Days = maxDays
		}
	}
	intervalMaxDays := maxBackfillDaysForInterval(interval)
	if req.Days < 1 || req.Days > intervalMaxDays {
		writeError(w, http.StatusBadRequest, fmt.Sprintf("days must be between 1 and %d for %s", intervalMaxDays, interval))
		return
	}
	if req.ToMs < 0 || req.ToMs > time.Now().Add(time.Minute).UnixMilli() {
		writeError(w, http.StatusBadRequest, "to_ms must not be in the future")
		return
	}

	payload, err := json.Marshal(backfillRequest{
		Symbol:   symbol,
		Interval: interval,
		Days:     req.Days,
		ToMs:     req.ToMs,
	})
	if err != nil {
		g.logger.Error("encode backfill request failed", "error", err)
		writeError(w, http.StatusInternalServerError, "could not build backfill request")
		return
	}

	result, status, err := g.postBackfill(r.Context(), r.Header.Get("X-Tenant-Id"), payload)
	if err != nil {
		g.logger.Error("alert service backfill failed", "error", err)
		writeError(w, http.StatusBadGateway, "alert service error")
		return
	}
	if status != http.StatusAccepted {
		g.logger.Warn("alert service rejected backfill", "status", status, "body", string(result))
		writeError(w, http.StatusBadRequest, backfillErrorMessage(result))
		return
	}

	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(http.StatusAccepted)
	_, _ = w.Write(result)
}

// postBackfill sends the job request to the alert service with the gateway's
// internal credentials and the already-authenticated tenant.
func (g *Gateway) postBackfill(ctx context.Context, tenantID string, body []byte) ([]byte, int, error) {
	endpoint := g.alertBaseURL + "/v1/admin/price-history/backfill"
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, endpoint, bytes.NewReader(body))
	if err != nil {
		return nil, 0, err
	}
	req.Header.Set("Content-Type", "application/json")
	if g.internalAuth != "" {
		req.Header.Set(InternalAuthHeader, g.internalAuth)
	}
	req.Header.Set("X-Tenant-Id", tenantID)

	resp, err := g.httpClient.Do(req)
	if err != nil {
		return nil, 0, err
	}
	defer resp.Body.Close()

	result, err := io.ReadAll(io.LimitReader(resp.Body, 64<<10))
	if err != nil {
		return nil, 0, err
	}
	return result, resp.StatusCode, nil
}

// backfillErrorMessage extracts FastAPI's detail field when the alert service
// rejected the job request, falling back to a generic message.
func backfillErrorMessage(body []byte) string {
	var detail struct {
		Detail string `json:"detail"`
		Error  string `json:"error"`
	}
	if err := json.Unmarshal(body, &detail); err == nil {
		if detail.Detail != "" {
			return detail.Detail
		}
		if detail.Error != "" {
			return detail.Error
		}
	}
	return "alert service rejected the backfill"
}
