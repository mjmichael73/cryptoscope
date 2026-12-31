package gateway

import (
	"context"
	"encoding/csv"
	"encoding/json"
	"log/slog"
	"net/http"
	"net/http/httputil"
	"net/url"
	"strconv"
	"strings"
	"time"

	"github.com/go-chi/chi/v5"
	"github.com/mojimich2015/cryptoscope/libs/go/ratelimit"
	cryptov1 "github.com/mojimich2015/cryptoscope/proto/cryptoscope/v1"
	"github.com/mojimich2015/cryptoscope/services/api-gateway/internal/auth"
	"github.com/mojimich2015/cryptoscope/services/api-gateway/internal/config"
)

// QueryService is the query-service read surface the gateway depends on. It is
// an interface so handlers and the stream hub can be tested with fakes.
type QueryService interface {
	GetCandles(ctx context.Context, tenantID, symbol, interval string, fromMs, toMs int64) ([]*cryptov1.Candle, error)
	GetIndicator(ctx context.Context, tenantID, symbol, interval, indicatorType string, period int32) ([]*cryptov1.IndicatorPoint, error)
	ListSymbols(ctx context.Context, tenantID string) ([]string, error)
	SearchSymbols(ctx context.Context, tenantID, query string, limit int32) ([]*cryptov1.SymbolSummary, error)
	GetDepth(ctx context.Context, tenantID, symbol string, limit int32) ([]*cryptov1.DepthSnapshot, error)
}

type Gateway struct {
	query        QueryService
	queryProxy   *httputil.ReverseProxy
	command      *httputil.ReverseProxy
	alert        *httputil.ReverseProxy
	logger       *slog.Logger
	mux          *chi.Mux
	metrics      *httpMetrics
	streamHub    *StreamHub
	sseLimiter   *SSEConnectionLimiter
	streamTokens *StreamTokenIssuer
	// internalAuth is presented to the downstream services so they can reject
	// callers that did not come through the gateway.
	internalAuth  string
	marketSymbols MarketSymbolStore
	// alertBaseURL is the internal alert-service origin used for admin imports
	// that need a transformed payload rather than a plain reverse proxy.
	alertBaseURL string
	httpClient   *http.Client
}

func New(query QueryService, cfg *config.Config, logger *slog.Logger, limiter *ratelimit.Limiter, keystore *auth.CachingKeyStore, symbolStores ...MarketSymbolStore) *Gateway {
	g := &Gateway{
		query:        query,
		logger:       logger,
		streamTokens: NewStreamTokenIssuer(cfg.StreamTokenSecret, cfg.StreamTokenTTL, logger),
		internalAuth: cfg.InternalAuthToken,
		alertBaseURL: strings.TrimRight(cfg.AlertHTTP, "/"),
		httpClient:   &http.Client{Timeout: 30 * time.Second},
	}
	if len(symbolStores) > 0 {
		g.marketSymbols = symbolStores[0]
	}

	target, err := url.Parse(cfg.CommandHTTP)
	if err != nil {
		logger.Error("invalid command service URL", "error", err)
		g.command = &httputil.ReverseProxy{}
	} else {
		g.command = httputil.NewSingleHostReverseProxy(target)
	}

	// The batched indicator read lives on query-service's REST surface, which
	// requires the same internal token as the command and alert proxies.
	queryTarget, err := url.Parse(cfg.QueryHTTP)
	if err != nil {
		logger.Error("invalid query service URL", "error", err)
		g.queryProxy = &httputil.ReverseProxy{}
	} else {
		g.queryProxy = httputil.NewSingleHostReverseProxy(queryTarget)
	}

	alertTarget, err := url.Parse(cfg.AlertHTTP)
	if err != nil {
		logger.Error("invalid alert service URL", "error", err)
		g.alert = &httputil.ReverseProxy{}
	} else {
		g.alert = httputil.NewSingleHostReverseProxy(alertTarget)
	}

	g.mux = chi.NewRouter()

	g.metrics = newHTTPMetrics()
	g.mux.Use(g.metrics.middleware)
	g.mux.Use(RecoveryMiddleware(logger))
	g.mux.Use(LoggingMiddleware(logger))
	g.mux.Use(SecurityHeaders)
	if len(cfg.CORSAllowedOrigins) > 0 {
		g.mux.Use(CORSAllowedOrigins(cfg.CORSAllowedOrigins))
	}
	g.mux.Use(StripInternalAuthHeader)
	g.mux.Use(TenantMiddleware(logger, cfg.DevMode))
	g.mux.Use(TenantForwardingMiddleware)

	g.mux.Get("/healthz", g.healthz)
	g.mux.Get("/healthz/alert-service", g.proxyToAlertHealth)
	g.mux.Get("/healthz/command-service", g.proxyToCommandHealth)

	authMW := auth.AuthMiddleware(keystore)
	if cfg.DevMode {
		authMW = func(next http.Handler) http.Handler {
			return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				next.ServeHTTP(w, r)
			})
		}
		logger.Warn("running in dev mode, auth is DISABLED")
	}

	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/candles", g.getCandles)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/candles/export", g.exportCandles)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/indicators", g.getIndicator)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/indicators/batch", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/screener", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/screener/export", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/leaderboard", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/ticker", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/volume-leaders", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/sentiment", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/compare", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/compare/export", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/basis", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/correlation", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/correlation/export", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/levels", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/volume-profile", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/anchored-vwap", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/risk", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/patterns", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/seasonality", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/mtf-alignment", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/price-action", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/regime", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/divergences", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/data-quality", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/smc", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/fibonacci", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/sessions", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/monte-carlo", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/pattern-stats", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/hurst", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/liquidity", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/volatility-cone", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/chart-types", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/cascades", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/kalman", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/garch", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/vpin", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/kyle-lambda", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/half-life", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/entropy", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/markov-regime", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/cointegration", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/lead-lag", g.proxyToQuery)
	// Large-print markers are served by query-service from the large_prints
	// table, so the same internal-token proxy applies.
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/large-prints", g.proxyToQuery)
	// Depth snapshots are read from the order_book_snapshots table, so they
	// follow the same internal-token proxy as the other market-data reads.
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/depth", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/liquidations", g.proxyToQuery)
	// The heatmap summarizes the same forced-order rows the tape reads.
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/liquidations/heatmap", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/book-imbalance", g.proxyToQuery)
	// Multi-horizon momentum rotation is a query-service analytics read.
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/momentum-rotation", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/breakouts", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/market-breadth", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/market-breadth/export", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/orderflow", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/footprint", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/symbols", g.listSymbols)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/symbols/search", g.searchSymbols)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/assets/search", g.proxyToQuery)

	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/watchlists", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/watchlists/import", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/watchlists/*", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/watchlists", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/watchlists/*", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Patch("/v1/watchlists/*", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Put("/v1/watchlists/*", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Delete("/v1/watchlists/*", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/alert-rules", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/alert-rules/import", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/alert-rules/bulk-status", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/alert-rules/bulk-snooze", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/alert-rules/bulk-delete", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/alert-rules/{rule_id}/duplicate", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Patch("/v1/alert-rules/*", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Delete("/v1/alert-rules/*", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/alert-templates", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/chart-analyses", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/chart-analyses", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/strategies", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/strategies", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/strategies/*", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Delete("/v1/strategies/*", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/chart-workspaces", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/chart-workspaces", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/chart-workspaces/*", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/chart-workspaces/*", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Put("/v1/chart-workspaces/*", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Patch("/v1/chart-workspaces/*", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Delete("/v1/chart-workspaces/*", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/dashboards", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/dashboards", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/dashboards/*", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Put("/v1/dashboards/*", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Patch("/v1/dashboards/*", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Delete("/v1/dashboards/*", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/dashboards/*", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/chart-notes", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/chart-notes", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/journal-insights", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/chart-notes/*", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Put("/v1/chart-notes/*", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Delete("/v1/chart-notes/*", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/copilot/conversations", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/copilot/conversations", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/copilot/conversations/*", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/copilot/conversations/*", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/copilot/usage", g.proxyToCommand)

	// Manual portfolios are command-owned holdings; the valuation read is a
	// pure pricing call on query-service (it needs only candles).
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/portfolios", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/portfolios", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/portfolios/*", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Put("/v1/portfolios/*", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Patch("/v1/portfolios/*", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Delete("/v1/portfolios/*", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/portfolios/*", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/portfolio-valuation", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/portfolio-risk", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/portfolio-rebalance", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/portfolio-drift", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/portfolio-stress", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/position-sizing", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/dca-simulator", g.proxyToQuery)
	// The anomaly radar is a query-side analytics read; its stream is a plain
	// SSE response proxied like replay.
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/anomalies", g.proxyToQuery)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/anomalies/stream", g.proxyToQuery)
	// Derivatives samples (funding, open interest, long/short) are owned by
	// alert-service's poller and read back from its PostgreSQL store.
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/derivatives", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/funding-arbitrage", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/funding-carry", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/alert-coverage", g.proxyToAlert)

	// Share links: management is tenant-authenticated, while the public read
	// (proxied to command-service) is a capability URL - the signed token is
	// the authorization, so no auth middleware runs on that one path.
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/shares", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/shares", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Delete("/v1/shares/*", g.proxyToCommand)
	g.mux.With(RateLimitMiddleware(limiter, logger)).Get("/v1/public/shares/*", g.proxyToCommand)

	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/alert-rules", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/alert-rules/*", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/triggers", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/triggers/summary", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/triggers/summary/export", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/triggers/stats", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/triggers/stats/export", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/trigger-markers", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/triggers/export", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/alert-insights", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/strategy-backtests", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/strategy-comparisons", g.proxyToAlert)
	// Paper portfolios: command-service owns creation and stopping, while
	// alert-service serves the marked-to-market readout.
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/paper-portfolios", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Patch("/v1/paper-portfolios/*", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/paper-portfolios", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/paper-portfolios/*", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/paper-fills", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/paper-portfolios/*", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Delete("/v1/paper-portfolios/*", g.proxyToCommand)
	// Replay practice trading is entirely command-owned: a session and its
	// manual orders are a tenant journal, not a live-candle evaluation.
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/replay-sessions", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/replay-sessions", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/replay-sessions/*", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/replay-sessions/*", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Delete("/v1/replay-sessions/{session_id}", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Delete("/v1/triggers", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/triggers/prune", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/triggers/ack-all", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/triggers/{trigger_id}/ack", g.proxyToAlert)

	// Rule backtests queue a tenant-owned alert-service run, so create returns
	// 202 and the client polls the run instead of waiting for the replay.
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).
		Post("/v1/alert-rules/{rule_id}/backtests", g.proxyToAlert)
	// Replay triggers evaluate a rule synchronously so the replay page can
	// interleave the markers with its paced stream.
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).
		Post("/v1/alert-rules/{rule_id}/replay-triggers", g.proxyToAlert)
	// A preview dry-runs an unsaved rule over recent candles; nothing is
	// persisted, so it is a synchronous alert-service read.
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).
		Post("/v1/alert-rules/preview", g.proxyToAlert)
	// Notification routing (HP-7): channel management, per-rule routing,
	// quiet hours/digest settings and delivery history all live in the alert
	// service, scoped by the verified tenant header.
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/notification-channels", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/notification-channels", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Patch("/v1/notification-channels/*", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Delete("/v1/notification-channels/*", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/notification-settings", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Put("/v1/notification-settings", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Put("/v1/alert-rules/{rule_id}/channels", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/notification-deliveries", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/notification-attempts", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/notification-digests", g.proxyToAlert)

	// Daily market digest: schedule settings and the stored reports.
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/market-digest-settings", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Put("/v1/market-digest-settings", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/market-digests", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/market-digests/*", g.proxyToAlert)

	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/backtests", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/backtests/{run_id}", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Delete("/v1/backtests/{run_id}", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/backtests/{run_id}/export", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).
		Post("/v1/backtests/{run_id}/cancel", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).
		Post("/v1/backtests/{run_id}/retry", g.proxyToAlert)

	// Walk-forward optimizations queue and poll the same way as backtests.
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).
		Post("/v1/alert-rules/{rule_id}/optimizations", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/optimizations", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/optimizations/{run_id}", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Delete("/v1/optimizations/{run_id}", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).
		Post("/v1/optimizations/{run_id}/cancel", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).
		Post("/v1/optimizations/{run_id}/retry", g.proxyToAlert)

	// Strategy sweeps share the optimizer queue but have their own reads.
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).
		Post("/v1/strategies/{strategy_id}/optimizations", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/strategy-optimizations", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/strategy-optimizations/{run_id}", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Delete("/v1/strategy-optimizations/{run_id}", g.proxyToAlert)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).
		Post("/v1/strategy-optimizations/{run_id}/cancel", g.proxyToAlert)

	// Saved screener screens are tenant-owned configuration, so they live
	// with the other command-service resources.
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/screener-screens", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Get("/v1/screener-screens", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Patch("/v1/screener-screens/{screen_id}", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Delete("/v1/screener-screens/{screen_id}", g.proxyToCommand)
	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/screener-screens/*", g.proxyToCommand)

	g.mux.With(authMW, RateLimitMiddleware(limiter, logger)).Post("/v1/candles/stream-token", g.createStreamToken)

	// Admin-only operations. DEV_MODE disables authentication, so the role
	// check is skipped there just like AuthMiddleware; production always
	// requires the realm role from the validated token.
	adminMW := RequireRealmRole("admin", logger)
	if cfg.DevMode {
		adminMW = func(next http.Handler) http.Handler { return next }
	}
	g.mux.With(authMW, adminMW, RateLimitMiddleware(limiter, logger)).
		Post("/v1/admin/price-history/backfill", g.backfillPriceHistory)
	g.mux.With(authMW, adminMW, RateLimitMiddleware(limiter, logger)).
		Get("/v1/admin/market-pairs/search", g.proxyToQuery)
	g.mux.With(authMW, adminMW, RateLimitMiddleware(limiter, logger)).
		Get("/v1/admin/market-symbols", g.listMarketSymbols)
	g.mux.With(authMW, adminMW, RateLimitMiddleware(limiter, logger)).
		Post("/v1/admin/market-symbols", g.addMarketSymbol)
	g.mux.With(authMW, adminMW, RateLimitMiddleware(limiter, logger)).
		Get("/v1/admin/price-history/backfill", g.proxyToAlert)
	g.mux.With(authMW, adminMW, RateLimitMiddleware(limiter, logger)).
		Get("/v1/admin/price-history/backfill/{job_id}", g.proxyToAlert)
	g.mux.With(authMW, adminMW, RateLimitMiddleware(limiter, logger)).
		Post("/v1/admin/price-history/backfill/{job_id}/cancel", g.proxyToAlert)
	g.mux.With(authMW, adminMW, RateLimitMiddleware(limiter, logger)).
		Post("/v1/admin/price-history/backfill/{job_id}/retry", g.proxyToAlert)

	g.sseLimiter = NewSSEConnectionLimiter(5, limiter, logger)
	g.mux.With(g.streamAuthMiddleware(authMW), g.sseLimiter.Middleware).Get("/v1/candles/stream", g.handleSSE)
	// Depth streams share the same short-lived token authorization; depth has
	// no interval, so the token's interval is not checked.
	g.mux.With(g.streamAuthMiddleware(authMW), g.sseLimiter.Middleware).Get("/v1/depth/stream", g.handleDepthSSE)
	// Replay is a long-lived SSE read, so it shares the stream authorization
	// (short-lived token in the query string) and the connection limiter, and
	// forwards to query-service's paced endpoint.
	g.mux.With(g.streamAuthMiddleware(authMW), g.sseLimiter.Middleware).Get("/v1/replay", g.proxyToQuery)

	g.streamHub = NewStreamHub(g, logger)

	return g
}

func (g *Gateway) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	g.mux.ServeHTTP(w, r)
}

func (g *Gateway) healthz(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(map[string]string{"status": "ok"})
}

func (g *Gateway) getCandles(w http.ResponseWriter, r *http.Request) {
	tenantID := r.Header.Get("X-Tenant-Id")
	symbol := r.URL.Query().Get("symbol")
	interval := r.URL.Query().Get("interval")
	fromMs, _ := strconv.ParseInt(r.URL.Query().Get("from_ms"), 10, 64)
	toMs, _ := strconv.ParseInt(r.URL.Query().Get("to_ms"), 10, 64)

	if symbol == "" {
		writeError(w, http.StatusBadRequest, "symbol is required")
		return
	}

	if interval == "" {
		interval = "1m"
	}
	if fromMs == 0 {
		fromMs = time.Now().Add(-24 * time.Hour).UnixMilli()
	}
	if toMs == 0 {
		toMs = time.Now().UnixMilli()
	}

	candles, err := g.query.GetCandles(r.Context(), tenantID, symbol, interval, fromMs, toMs)
	if err != nil {
		g.logger.Error("get candles failed", "error", err)
		writeError(w, http.StatusInternalServerError, "query service error")
		return
	}

	writeJSON(w, http.StatusOK, map[string]any{"candles": candleResponses(candles)})
}

func (g *Gateway) getIndicator(w http.ResponseWriter, r *http.Request) {
	tenantID := r.Header.Get("X-Tenant-Id")
	symbol := r.URL.Query().Get("symbol")
	indicatorType := r.URL.Query().Get("type")
	interval := r.URL.Query().Get("interval")
	period, _ := strconv.ParseInt(r.URL.Query().Get("period"), 10, 32)

	if symbol == "" {
		writeError(w, http.StatusBadRequest, "symbol is required")
		return
	}
	if indicatorType == "" {
		writeError(w, http.StatusBadRequest, "type is required (sma, ema, volatility)")
		return
	}
	if interval == "" {
		interval = "1m"
	}

	points, err := g.query.GetIndicator(r.Context(), tenantID, symbol, interval, indicatorType, int32(period))
	if err != nil {
		g.logger.Error("get indicator failed", "error", err)
		writeError(w, http.StatusInternalServerError, "query service error")
		return
	}

	writeJSON(w, http.StatusOK, map[string]any{"points": indicatorResponses(points)})
}

func (g *Gateway) listSymbols(w http.ResponseWriter, r *http.Request) {
	tenantID := r.Header.Get("X-Tenant-Id")

	symbols, err := g.query.ListSymbols(r.Context(), tenantID)
	if err != nil {
		g.logger.Error("list symbols failed", "error", err)
		writeError(w, http.StatusInternalServerError, "query service error")
		return
	}

	writeJSON(w, http.StatusOK, map[string]any{"symbols": nonil(symbols)})
}

func (g *Gateway) searchSymbols(w http.ResponseWriter, r *http.Request) {
	tenantID := r.Header.Get("X-Tenant-Id")
	q := r.URL.Query().Get("q")
	limitStr := r.URL.Query().Get("limit")

	limit := 50
	if limitStr != "" {
		parsed, err := strconv.Atoi(limitStr)
		if err != nil || parsed < 1 || parsed > 200 {
			writeError(w, http.StatusBadRequest, "limit must be between 1 and 200")
			return
		}
		limit = parsed
	}
	if len(q) > 100 {
		writeError(w, http.StatusBadRequest, "q must be at most 100 characters")
		return
	}

	summaries, err := g.query.SearchSymbols(r.Context(), tenantID, q, int32(limit))
	if err != nil {
		g.logger.Error("search symbols failed", "error", err)
		writeError(w, http.StatusInternalServerError, "query service error")
		return
	}

	writeJSON(w, http.StatusOK, map[string]any{"symbols": nonil(summaries)})
}

func (g *Gateway) exportCandles(w http.ResponseWriter, r *http.Request) {
	tenantID := r.Header.Get("X-Tenant-Id")
	symbol := r.URL.Query().Get("symbol")
	interval := r.URL.Query().Get("interval")
	fromMs, _ := strconv.ParseInt(r.URL.Query().Get("from_ms"), 10, 64)
	toMs, _ := strconv.ParseInt(r.URL.Query().Get("to_ms"), 10, 64)
	format := strings.ToLower(strings.TrimSpace(r.URL.Query().Get("format")))

	if symbol == "" {
		writeError(w, http.StatusBadRequest, "symbol is required")
		return
	}
	if interval == "" {
		interval = "1m"
	}
	if fromMs == 0 {
		fromMs = time.Now().Add(-24 * time.Hour).UnixMilli()
	}
	if toMs == 0 {
		toMs = time.Now().UnixMilli()
	}
	if format == "" {
		format = "csv"
	}
	if format != "csv" && format != "json" {
		writeError(w, http.StatusBadRequest, "format must be csv or json")
		return
	}

	candles, err := g.query.GetCandles(r.Context(), tenantID, symbol, interval, fromMs, toMs)
	if err != nil {
		g.logger.Error("export candles failed", "error", err)
		writeError(w, http.StatusInternalServerError, "query service error")
		return
	}

	filename := safeExportFilenamePart(symbol) + "_" + safeExportFilenamePart(interval) + "_candles." + format
	w.Header().Set("Content-Disposition", `attachment; filename="`+filename+`"`)

	if format == "json" {
		writeJSON(w, http.StatusOK, exportCandleResponses(candles))
		return
	}

	w.Header().Set("Content-Type", "text/csv; charset=utf-8")
	w.WriteHeader(http.StatusOK)
	writer := csv.NewWriter(w)
	if err := writer.Write([]string{"open_time_ms", "open_time", "open", "high", "low", "close", "volume", "buy_volume"}); err != nil {
		g.logger.Warn("write candle export header failed", "error", err)
		return
	}
	for _, candle := range candles {
		if err := writer.Write(exportCandleRow(candle)); err != nil {
			g.logger.Warn("write candle export row failed", "error", err)
			return
		}
	}
	writer.Flush()
	if err := writer.Error(); err != nil {
		g.logger.Warn("flush candle export failed", "error", err)
	}
}

// createStreamToken exchanges an authenticated request for a short-lived,
// tenant-bound token that an EventSource connection can carry in its URL. The
// token covers one interval and up to maxStreamSymbols symbols, so a watchlist
// can stream over a single connection.
func (g *Gateway) createStreamToken(w http.ResponseWriter, r *http.Request) {
	tenantID := r.Header.Get("X-Tenant-Id")
	if tenantID == "" {
		writeError(w, http.StatusUnauthorized, "tenant identity is required")
		return
	}

	requested, ok := requestedStreamSymbols(r)
	if !ok || len(requested) == 0 {
		writeError(w, http.StatusBadRequest, "symbols is required and must hold 1-20 comma-separated uppercase symbols")
		return
	}
	interval, ok := normalizeStreamInterval(r.URL.Query().Get("interval"))
	if !ok {
		writeError(w, http.StatusBadRequest, "unsupported interval")
		return
	}

	token, expiresAt, err := g.streamTokens.Issue(tenantID, requested, interval)
	if err != nil {
		g.logger.Error("issue stream token failed", "error", err)
		writeError(w, http.StatusInternalServerError, "could not issue stream token")
		return
	}

	w.Header().Set("Cache-Control", "no-store")
	writeJSON(w, http.StatusOK, map[string]any{
		"token":      token,
		"expires_at": expiresAt.UnixMilli(),
		"expires_in": int(g.streamTokens.TTL().Seconds()),
	})
}

func (g *Gateway) proxyToCommand(w http.ResponseWriter, r *http.Request) {
	g.addInternalAuth(r)
	g.command.ServeHTTP(w, r)
}

func (g *Gateway) proxyToAlert(w http.ResponseWriter, r *http.Request) {
	g.addInternalAuth(r)
	g.alert.ServeHTTP(w, r)
}

func (g *Gateway) proxyToQuery(w http.ResponseWriter, r *http.Request) {
	g.addInternalAuth(r)
	g.queryProxy.ServeHTTP(w, r)
}

func (g *Gateway) proxyToCommandHealth(w http.ResponseWriter, r *http.Request) {
	r.URL.Path = "/healthz"
	g.addInternalAuth(r)
	g.command.ServeHTTP(w, r)
}

func (g *Gateway) proxyToAlertHealth(w http.ResponseWriter, r *http.Request) {
	r.URL.Path = "/healthz"
	g.addInternalAuth(r)
	g.alert.ServeHTTP(w, r)
}

// addInternalAuth stamps the outgoing service request with the shared token.
func (g *Gateway) addInternalAuth(r *http.Request) {
	if g.internalAuth == "" {
		r.Header.Del(InternalAuthHeader)
		return
	}
	r.Header.Set(InternalAuthHeader, g.internalAuth)
}

// streamIntervalMs is the width of each supported candle interval. The stream
// hub uses it to bound its read window and to seed the last delivered bar.
var streamIntervalMs = map[string]time.Duration{
	"1m": time.Minute,
	"5m": 5 * time.Minute,
	"1h": time.Hour,
	"1d": 24 * time.Hour,
}

// normalizeStreamSymbol accepts the exchange-style symbols carried in candle
// data and rejects anything that could not name a series.
func normalizeStreamSymbol(raw string) (string, bool) {
	symbol := strings.ToUpper(strings.TrimSpace(raw))
	if len(symbol) < 3 || len(symbol) > 24 {
		return "", false
	}
	for _, r := range symbol {
		if (r < 'A' || r > 'Z') && (r < '0' || r > '9') {
			return "", false
		}
	}
	return symbol, true
}

func normalizeStreamInterval(raw string) (string, bool) {
	interval := strings.ToLower(strings.TrimSpace(raw))
	if interval == "" {
		interval = "1m"
	}
	if _, ok := streamIntervalMs[interval]; !ok {
		return "", false
	}
	return interval, true
}

func nonil[T any](s []T) []T {
	if s == nil {
		return []T{}
	}
	return s
}

type candleResponse struct {
	OpenTimeMs int64   `json:"open_time_ms"`
	Open       float64 `json:"open"`
	High       float64 `json:"high"`
	Low        float64 `json:"low"`
	Close      float64 `json:"close"`
	Volume     float64 `json:"volume"`
	BuyVolume  float64 `json:"buy_volume"`
}

func candleResponses(candles []*cryptov1.Candle) []candleResponse {
	responses := make([]candleResponse, 0, len(candles))
	for _, candle := range candles {
		responses = append(responses, candleResponse{
			OpenTimeMs: candle.OpenTime,
			Open:       candle.Open,
			High:       candle.High,
			Low:        candle.Low,
			Close:      candle.Close,
			Volume:     candle.Volume,
			BuyVolume:  candle.BuyVolume,
		})
	}
	return responses
}

// exportCandleResponse is the JSON download shape for /v1/candles/export. It
// mirrors the query-service export: a flat array with an ISO-8601 open_time.
type exportCandleResponse struct {
	OpenTimeMs int64   `json:"open_time_ms"`
	OpenTime   string  `json:"open_time"`
	Open       float64 `json:"open"`
	High       float64 `json:"high"`
	Low        float64 `json:"low"`
	Close      float64 `json:"close"`
	Volume     float64 `json:"volume"`
	BuyVolume  float64 `json:"buy_volume"`
}

func exportCandleResponses(candles []*cryptov1.Candle) []exportCandleResponse {
	responses := make([]exportCandleResponse, 0, len(candles))
	for _, candle := range candles {
		responses = append(responses, exportCandleResponse{
			OpenTimeMs: candle.OpenTime,
			OpenTime:   time.UnixMilli(candle.OpenTime).UTC().Format("2006-01-02T15:04:05.000Z07:00"),
			Open:       candle.Open,
			High:       candle.High,
			Low:        candle.Low,
			Close:      candle.Close,
			Volume:     candle.Volume,
			BuyVolume:  candle.BuyVolume,
		})
	}
	return responses
}

// exportCandleRow renders one candle for CSV. Columns match the query-service
// export: open_time_ms, open_time, open, high, low, close, volume, buy_volume.
func exportCandleRow(candle *cryptov1.Candle) []string {
	return []string{
		strconv.FormatInt(candle.OpenTime, 10),
		time.UnixMilli(candle.OpenTime).UTC().Format("2006-01-02T15:04:05.000Z07:00"),
		strconv.FormatFloat(candle.Open, 'f', -1, 64),
		strconv.FormatFloat(candle.High, 'f', -1, 64),
		strconv.FormatFloat(candle.Low, 'f', -1, 64),
		strconv.FormatFloat(candle.Close, 'f', -1, 64),
		strconv.FormatFloat(candle.Volume, 'f', -1, 64),
		strconv.FormatFloat(candle.BuyVolume, 'f', -1, 64),
	}
}

// safeExportFilenamePart keeps download filenames to characters that are safe
// inside a quoted Content-Disposition filename, replacing anything else.
func safeExportFilenamePart(value string) string {
	var b strings.Builder
	for _, r := range value {
		switch {
		case r >= 'a' && r <= 'z', r >= 'A' && r <= 'Z', r >= '0' && r <= '9', r == '-', r == '_', r == '.':
			b.WriteRune(r)
		default:
			b.WriteByte('_')
		}
	}
	if b.Len() == 0 {
		return "candles"
	}
	return b.String()
}

type indicatorResponse struct {
	TimeMs int64   `json:"time_ms"`
	Value  float64 `json:"value"`
}

func indicatorResponses(points []*cryptov1.IndicatorPoint) []indicatorResponse {
	responses := make([]indicatorResponse, 0, len(points))
	for _, point := range points {
		responses = append(responses, indicatorResponse{
			TimeMs: point.Time,
			Value:  point.Value,
		})
	}
	return responses
}

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	json.NewEncoder(w).Encode(v)
}

func writeError(w http.ResponseWriter, status int, msg string) {
	writeJSON(w, status, map[string]string{"error": msg})
}
