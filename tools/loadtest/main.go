// Command loadtest measures the gateway's read path and SSE delivery so a
// latency/throughput baseline can be recorded instead of estimated.
//
// It needs no dependencies beyond the Go standard library, so the same harness
// runs against a local Compose stack, staging, or a Kind cluster. Results are
// written to a JSON file and summarized on stdout.
//
// Usage:
//
//	go run . -base http://localhost:8080 -duration 60s
//	go run . -base https://staging.example -bearer "$TOKEN" -scenario stream
package main

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"sort"
	"strings"
	"sync"
	"time"
)

// endpoint is one read path the API scenario exercises.
type endpoint struct {
	name string
	path string
}

func apiEndpoints(symbol, interval string) []endpoint {
	query := "symbol=" + url.QueryEscape(symbol) + "&interval=" + url.QueryEscape(interval)
	return []endpoint{
		{name: "candles", path: "/v1/candles?" + query},
		{name: "indicators_batch", path: "/v1/indicators/batch?" + query + "&types=sma,ema,rsi,macd,atr,cvd&period=14"},
		{name: "screener", path: "/v1/screener?interval=1h&days=7&sigma=2"},
	}
}

// config is one load-test run.
type config struct {
	Base        string
	Symbol      string
	Interval    string
	Tenant      string
	Bearer      string
	Duration    time.Duration
	Concurrency int
	Scenario    string
	Timeout     time.Duration
}

// endpointResult accumulates one endpoint's samples.
type endpointResult struct {
	Name        string        `json:"endpoint"`
	Requests    int64         `json:"requests"`
	Errors      int64         `json:"errors"`
	RateLimited int64         `json:"rate_limited"`
	StatusCodes map[int]int64 `json:"status_codes"`
	P50Ms       float64       `json:"p50_ms"`
	P95Ms       float64       `json:"p95_ms"`
	P99Ms       float64       `json:"p99_ms"`
	Throughput  float64       `json:"requests_per_second"`
	latencies   []time.Duration
}

// streamResult accumulates SSE delivery samples.
type streamResult struct {
	Connections    int64   `json:"connections"`
	Events         int64   `json:"events"`
	Errors         int64   `json:"errors"`
	ConnectP50Ms   float64 `json:"connect_p50_ms"`
	ConnectP95Ms   float64 `json:"connect_p95_ms"`
	EventsPerSec   float64 `json:"events_per_second"`
	connectLatency []time.Duration
}

// report is the JSON artifact written by a run.
type report struct {
	Base        string           `json:"base"`
	Scenario    string           `json:"scenario"`
	StartedAt   string           `json:"started_at"`
	DurationSec float64          `json:"duration_seconds"`
	Concurrency int              `json:"concurrency"`
	Endpoints   []endpointResult `json:"endpoints,omitempty"`
	Stream      *streamResult    `json:"stream,omitempty"`
}

func main() {
	cfg := config{}
	flag.StringVar(&cfg.Base, "base", "http://localhost:8080", "gateway base URL")
	flag.StringVar(&cfg.Symbol, "symbol", "BTCUSDT", "symbol for read paths")
	flag.StringVar(&cfg.Interval, "interval", "1m", "candle interval")
	flag.StringVar(&cfg.Tenant, "tenant", "", "X-Tenant-Id for development mode")
	flag.StringVar(&cfg.Bearer, "bearer", "", "Authorization bearer token")
	flag.DurationVar(&cfg.Duration, "duration", 30*time.Second, "run duration")
	flag.IntVar(&cfg.Concurrency, "concurrency", 8, "parallel clients")
	flag.StringVar(&cfg.Scenario, "scenario", "api", "api, stream, or all")
	flag.DurationVar(&cfg.Timeout, "timeout", 30*time.Second, "per-request timeout")
	out := flag.String("out", "", "write the JSON report here (default loadtest-<scenario>.json)")
	flag.Parse()

	if cfg.Concurrency < 1 {
		fmt.Fprintln(os.Stderr, "concurrency must be at least 1")
		os.Exit(2)
	}
	if cfg.Scenario != "api" && cfg.Scenario != "stream" && cfg.Scenario != "all" {
		fmt.Fprintf(os.Stderr, "unknown scenario %q\n", cfg.Scenario)
		os.Exit(2)
	}

	client := &http.Client{Timeout: cfg.Timeout}
	rep, err := run(context.Background(), client, cfg)
	if err != nil {
		fmt.Fprintln(os.Stderr, "load test failed:", err)
		os.Exit(1)
	}
	if *out == "" {
		*out = fmt.Sprintf("loadtest-%s.json", cfg.Scenario)
	}
	blob, err := json.MarshalIndent(rep, "", "  ")
	if err != nil {
		fmt.Fprintln(os.Stderr, "encode report:", err)
		os.Exit(1)
	}
	if err := os.WriteFile(*out, append(blob, '\n'), 0o644); err != nil {
		fmt.Fprintln(os.Stderr, "write report:", err)
		os.Exit(1)
	}
	printReport(rep, os.Stdout)
	fmt.Fprintf(os.Stdout, "\nreport written to %s\n", *out)
}

// run executes the requested scenarios and returns the report.
func run(ctx context.Context, client *http.Client, cfg config) (report, error) {
	if cfg.Duration <= 0 {
		return report{}, errors.New("duration must be positive")
	}
	rep := report{
		Base:        cfg.Base,
		Scenario:    cfg.Scenario,
		StartedAt:   time.Now().UTC().Format(time.RFC3339),
		DurationSec: cfg.Duration.Seconds(),
		Concurrency: cfg.Concurrency,
	}
	if cfg.Scenario == "api" || cfg.Scenario == "all" {
		rep.Endpoints = runAPI(ctx, client, cfg)
	}
	if cfg.Scenario == "stream" || cfg.Scenario == "all" {
		stream, err := runStream(ctx, client, cfg)
		if err != nil {
			return report{}, err
		}
		rep.Stream = stream
	}
	return rep, nil
}

// runAPI drives every read endpoint from cfg.Concurrency workers.
func runAPI(ctx context.Context, client *http.Client, cfg config) []endpointResult {
	endpoints := apiEndpoints(cfg.Symbol, cfg.Interval)
	results := make([]endpointResult, len(endpoints))
	for i := range results {
		results[i] = endpointResult{Name: endpoints[i].name, StatusCodes: map[int]int64{}}
	}
	var mu sync.Mutex
	deadline := time.Now().Add(cfg.Duration)

	var wg sync.WaitGroup
	for worker := 0; worker < cfg.Concurrency; worker++ {
		wg.Add(1)
		go func(worker int) {
			defer wg.Done()
			for i := worker; time.Now().Before(deadline); i++ {
				index := i % len(endpoints)
				start := time.Now()
				status, err := doRequest(ctx, client, cfg, endpoints[index].path)
				elapsed := time.Since(start)

				mu.Lock()
				results[index].Requests++
				results[index].StatusCodes[status]++
				results[index].latencies = append(results[index].latencies, elapsed)
				switch {
				case status == http.StatusTooManyRequests:
					// Backpressure, not a server failure: a run that hits the
					// limiter is measuring the limiter, not the read path.
					results[index].RateLimited++
				case err != nil || status >= 500:
					results[index].Errors++
				}
				mu.Unlock()
			}
		}(worker)
	}
	wg.Wait()

	for i := range results {
		summarizeEndpoint(&results[i], cfg.Duration)
	}
	return results
}

// doRequest performs one GET and drains the body so connections are reused.
func doRequest(ctx context.Context, client *http.Client, cfg config, path string) (int, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, strings.TrimRight(cfg.Base, "/")+path, nil)
	if err != nil {
		return 0, err
	}
	req.Header.Set("Authorization", "Bearer "+cfg.Bearer)
	if cfg.Tenant != "" {
		req.Header.Set("X-Tenant-Id", cfg.Tenant)
	}
	resp, err := client.Do(req)
	if err != nil {
		return 0, err
	}
	defer resp.Body.Close()
	_, _ = io.Copy(io.Discard, resp.Body)
	return resp.StatusCode, nil
}

func summarizeEndpoint(result *endpointResult, duration time.Duration) {
	result.P50Ms, result.P95Ms, result.P99Ms = percentiles(result.latencies)
	if seconds := duration.Seconds(); seconds > 0 {
		result.Throughput = float64(result.Requests) / seconds
	}
	result.latencies = nil
}

// streamRetryDelay keeps a failing or rejected connection from turning into a
// tight reconnect loop against the gateway.
const streamRetryDelay = 500 * time.Millisecond

// runStream opens one SSE connection per worker and counts candle events.
func runStream(ctx context.Context, client *http.Client, cfg config) (*streamResult, error) {
	result := &streamResult{}
	var mu sync.Mutex
	deadline := time.Now().Add(cfg.Duration)

	var wg sync.WaitGroup
	for worker := 0; worker < cfg.Concurrency; worker++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for time.Now().Before(deadline) {
				// Tokens are short-lived and the server caps a connection's
				// lifetime, so every reconnect needs a fresh one.
				token, err := mintStreamToken(ctx, client, cfg)
				if err != nil {
					mu.Lock()
					result.Errors++
					mu.Unlock()
					if ctx.Err() != nil {
						return
					}
					time.Sleep(streamRetryDelay)
					continue
				}
				events, connectLatency, err := readStream(ctx, client, cfg, token, deadline)
				mu.Lock()
				result.Connections++
				result.Events += events
				if err != nil {
					result.Errors++
				}
				result.connectLatency = append(result.connectLatency, connectLatency)
				mu.Unlock()
				if ctx.Err() != nil {
					return
				}
				if err != nil {
					time.Sleep(streamRetryDelay)
				}
			}
		}()
	}
	wg.Wait()

	result.ConnectP50Ms, result.ConnectP95Ms, _ = percentiles(result.connectLatency)
	if seconds := cfg.Duration.Seconds(); seconds > 0 {
		result.EventsPerSec = float64(result.Events) / seconds
	}
	result.connectLatency = nil
	if result.Events == 0 {
		return result, errors.New("stream scenario received no events; check the token, tenant, and that candles are flowing")
	}
	return result, nil
}

// mintStreamToken exchanges the caller's credentials for an SSE token.
func mintStreamToken(ctx context.Context, client *http.Client, cfg config) (string, error) {
	path := "/v1/candles/stream-token?symbols=" + url.QueryEscape(cfg.Symbol) +
		"&interval=" + url.QueryEscape(cfg.Interval)
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, strings.TrimRight(cfg.Base, "/")+path, nil)
	if err != nil {
		return "", err
	}
	req.Header.Set("Authorization", "Bearer "+cfg.Bearer)
	if cfg.Tenant != "" {
		req.Header.Set("X-Tenant-Id", cfg.Tenant)
	}
	resp, err := client.Do(req)
	if err != nil {
		return "", err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		body, _ := io.ReadAll(io.LimitReader(resp.Body, 512))
		return "", fmt.Errorf("stream token returned %d: %s", resp.StatusCode, strings.TrimSpace(string(body)))
	}
	var payload struct {
		Token string `json:"token"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&payload); err != nil {
		return "", err
	}
	if payload.Token == "" {
		return "", errors.New("stream token response carried no token")
	}
	return payload.Token, nil
}

// readStream reads one SSE connection until the deadline or the server closes it.
func readStream(ctx context.Context, client *http.Client, cfg config, token string, deadline time.Time) (int64, time.Duration, error) {
	streamCtx, cancel := context.WithDeadline(ctx, deadline)
	defer cancel()

	start := time.Now()
	path := "/v1/candles/stream?token=" + url.QueryEscape(token) +
		"&symbols=" + url.QueryEscape(cfg.Symbol) + "&interval=" + url.QueryEscape(cfg.Interval)
	req, err := http.NewRequestWithContext(streamCtx, http.MethodGet, strings.TrimRight(cfg.Base, "/")+path, nil)
	if err != nil {
		return 0, 0, err
	}
	if cfg.Bearer != "" {
		req.Header.Set("Authorization", "Bearer "+cfg.Bearer)
	}
	resp, err := client.Do(req)
	connectLatency := time.Since(start)
	if err != nil {
		return 0, connectLatency, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return 0, connectLatency, fmt.Errorf("stream returned %d", resp.StatusCode)
	}

	var events int64
	scanner := bufio.NewScanner(resp.Body)
	scanner.Buffer(make([]byte, 0, 64*1024), 1024*1024)
	for scanner.Scan() {
		// The gateway writes one data line per event.
		if strings.HasPrefix(scanner.Text(), "data:") {
			events++
		}
	}
	if err := scanner.Err(); err != nil && streamCtx.Err() == nil {
		return events, connectLatency, err
	}
	return events, connectLatency, nil
}

// percentiles returns p50, p95, and p99 in milliseconds.
func percentiles(samples []time.Duration) (float64, float64, float64) {
	if len(samples) == 0 {
		return 0, 0, 0
	}
	sorted := append([]time.Duration(nil), samples...)
	sort.Slice(sorted, func(i, j int) bool { return sorted[i] < sorted[j] })
	return msAt(sorted, 0.50), msAt(sorted, 0.95), msAt(sorted, 0.99)
}

func msAt(sorted []time.Duration, q float64) float64 {
	index := int(float64(len(sorted)-1) * q)
	return float64(sorted[index].Microseconds()) / 1000
}

func printReport(rep report, w io.Writer) {
	fmt.Fprintf(w, "scenario %s against %s (%d clients, %.0fs)\n",
		rep.Scenario, rep.Base, rep.Concurrency, rep.DurationSec)
	for _, endpoint := range rep.Endpoints {
		fmt.Fprintf(w, "  %-18s requests=%-6d errors=%-4d 429=%-5d p50=%.1fms p95=%.1fms p99=%.1fms rps=%.1f\n",
			endpoint.Name, endpoint.Requests, endpoint.Errors, endpoint.RateLimited,
			endpoint.P50Ms, endpoint.P95Ms, endpoint.P99Ms, endpoint.Throughput)
	}
	if rep.Stream != nil {
		fmt.Fprintf(w, "  %-18s connections=%-4d events=%-6d errors=%-3d connect p50=%.1fms p95=%.1fms eps=%.2f\n",
			"sse", rep.Stream.Connections, rep.Stream.Events, rep.Stream.Errors,
			rep.Stream.ConnectP50Ms, rep.Stream.ConnectP95Ms, rep.Stream.EventsPerSec)
	}
}
