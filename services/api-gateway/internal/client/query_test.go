package client

import (
	"context"
	"net"
	"strings"
	"testing"

	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/status"

	cryptov1 "github.com/mojimich2015/cryptoscope/proto/cryptoscope/v1"
)

func TestIntervalFromStringDefaultsTo1m(t *testing.T) {
	if got := intervalFromString(""); got != cryptov1.Interval_INTERVAL_1M {
		t.Fatalf("expected INTERVAL_1M, got %v", got)
	}
}

func TestIntervalFromStringUnknownDefaultsTo1m(t *testing.T) {
	if got := intervalFromString("invalid"); got != cryptov1.Interval_INTERVAL_1M {
		t.Fatalf("expected INTERVAL_1M, got %v", got)
	}
}

func TestIntervalFromString1m(t *testing.T) {
	if got := intervalFromString("1m"); got != cryptov1.Interval_INTERVAL_1M {
		t.Fatalf("expected INTERVAL_1M, got %v", got)
	}
}

func TestIntervalFromString5m(t *testing.T) {
	if got := intervalFromString("5m"); got != cryptov1.Interval_INTERVAL_5M {
		t.Fatalf("expected INTERVAL_5M, got %v", got)
	}
}

func TestIntervalFromString1h(t *testing.T) {
	if got := intervalFromString("1h"); got != cryptov1.Interval_INTERVAL_1H {
		t.Fatalf("expected INTERVAL_1H, got %v", got)
	}
}

func TestIntervalFromString1d(t *testing.T) {
	if got := intervalFromString("1d"); got != cryptov1.Interval_INTERVAL_1D {
		t.Fatalf("expected INTERVAL_1D, got %v", got)
	}
}

type fakeQueryClient struct {
	candlesReq   *cryptov1.GetCandlesRequest
	indicatorReq *cryptov1.GetIndicatorRequest
	symbolsReq   *cryptov1.ListSymbolsRequest
	searchReq    *cryptov1.SearchSymbolsRequest
	depthReq     *cryptov1.GetDepthRequest
	err          error
}

func (f *fakeQueryClient) GetCandles(ctx context.Context, in *cryptov1.GetCandlesRequest, opts ...grpc.CallOption) (*cryptov1.GetCandlesResponse, error) {
	f.candlesReq = in
	if f.err != nil {
		return nil, f.err
	}
	return &cryptov1.GetCandlesResponse{Candles: []*cryptov1.Candle{{OpenTime: 1, Close: 2}}}, nil
}

func (f *fakeQueryClient) GetIndicator(ctx context.Context, in *cryptov1.GetIndicatorRequest, opts ...grpc.CallOption) (*cryptov1.GetIndicatorResponse, error) {
	f.indicatorReq = in
	if f.err != nil {
		return nil, f.err
	}
	return &cryptov1.GetIndicatorResponse{Points: []*cryptov1.IndicatorPoint{{Time: 5, Value: 6}}}, nil
}

func (f *fakeQueryClient) ListSymbols(ctx context.Context, in *cryptov1.ListSymbolsRequest, opts ...grpc.CallOption) (*cryptov1.ListSymbolsResponse, error) {
	f.symbolsReq = in
	if f.err != nil {
		return nil, f.err
	}
	return &cryptov1.ListSymbolsResponse{Symbols: []string{"BTCUSDT"}}, nil
}

func (f *fakeQueryClient) SearchSymbols(ctx context.Context, in *cryptov1.SearchSymbolsRequest, opts ...grpc.CallOption) (*cryptov1.SearchSymbolsResponse, error) {
	f.searchReq = in
	if f.err != nil {
		return nil, f.err
	}
	return &cryptov1.SearchSymbolsResponse{Symbols: []*cryptov1.SymbolSummary{{Symbol: "BTCUSDT"}}}, nil
}

func (f *fakeQueryClient) GetDepth(ctx context.Context, in *cryptov1.GetDepthRequest, opts ...grpc.CallOption) (*cryptov1.GetDepthResponse, error) {
	f.depthReq = in
	if f.err != nil {
		return nil, f.err
	}
	return &cryptov1.GetDepthResponse{
		Symbol: in.Symbol,
		Snapshots: []*cryptov1.DepthSnapshot{{
			TsMs:   7,
			Source: "binance",
			Bids:   []*cryptov1.DepthLevel{{Price: 1, Size: 2}},
			Asks:   []*cryptov1.DepthLevel{{Price: 3, Size: 4}},
		}},
	}, nil
}

func TestGetCandlesMapsTheRequest(t *testing.T) {
	fake := &fakeQueryClient{}
	c := &QueryClient{client: fake, token: "tok"}

	candles, err := c.GetCandles(context.Background(), "tenant-1", "BTCUSDT", "5m", 10, 20)
	if err != nil {
		t.Fatal(err)
	}
	if len(candles) != 1 || candles[0].Close != 2 {
		t.Fatalf("unexpected candles: %v", candles)
	}
	req := fake.candlesReq
	if req.TenantId != "tenant-1" || req.Symbol != "BTCUSDT" ||
		req.Interval != cryptov1.Interval_INTERVAL_5M || req.FromMs != 10 || req.ToMs != 20 {
		t.Fatalf("unexpected request: %v", req)
	}
}

func TestGetIndicatorMapsTheRequest(t *testing.T) {
	fake := &fakeQueryClient{}
	c := &QueryClient{client: fake}

	points, err := c.GetIndicator(context.Background(), "tenant-1", "BTCUSDT", "1h", "rsi", 14)
	if err != nil {
		t.Fatal(err)
	}
	if len(points) != 1 || points[0].Value != 6 {
		t.Fatalf("unexpected points: %v", points)
	}
	req := fake.indicatorReq
	if req.Interval != cryptov1.Interval_INTERVAL_1H || req.Type != "rsi" || req.Period != 14 {
		t.Fatalf("unexpected request: %v", req)
	}
}

func TestListSymbolsMapsTheRequest(t *testing.T) {
	fake := &fakeQueryClient{}
	c := &QueryClient{client: fake}

	symbols, err := c.ListSymbols(context.Background(), "tenant-1")
	if err != nil {
		t.Fatal(err)
	}
	if len(symbols) != 1 || symbols[0] != "BTCUSDT" {
		t.Fatalf("unexpected symbols: %v", symbols)
	}
	if fake.symbolsReq.TenantId != "tenant-1" {
		t.Fatalf("unexpected request: %v", fake.symbolsReq)
	}
}

func TestSearchSymbolsMapsTheRequest(t *testing.T) {
	fake := &fakeQueryClient{}
	c := &QueryClient{client: fake}

	summaries, err := c.SearchSymbols(context.Background(), "tenant-1", "btc", 25)
	if err != nil {
		t.Fatal(err)
	}
	if len(summaries) != 1 || summaries[0].Symbol != "BTCUSDT" {
		t.Fatalf("unexpected summaries: %v", summaries)
	}
	req := fake.searchReq
	if req.Query != "btc" || req.Limit != 25 {
		t.Fatalf("unexpected request: %v", req)
	}
}

func TestQueryMethodsWrapErrors(t *testing.T) {
	fake := &fakeQueryClient{err: status.Error(codes.Unavailable, "down")}
	c := &QueryClient{client: fake}
	calls := map[string]func() error{
		"get candles": func() error {
			_, err := c.GetCandles(context.Background(), "t", "s", "1m", 0, 1)
			return err
		},
		"get indicator": func() error {
			_, err := c.GetIndicator(context.Background(), "t", "s", "1m", "sma", 2)
			return err
		},
		"list symbols": func() error {
			_, err := c.ListSymbols(context.Background(), "t")
			return err
		},
		"search symbols": func() error {
			_, err := c.SearchSymbols(context.Background(), "t", "q", 1)
			return err
		},
	}
	for prefix, call := range calls {
		err := call()
		if err == nil || !strings.Contains(err.Error(), prefix) {
			t.Fatalf("%s: expected a wrapped error, got %v", prefix, err)
		}
	}
}

func TestWithAuthAddsTheTokenOnlyWhenSet(t *testing.T) {
	authed := (&QueryClient{token: "tok"}).withAuth(context.Background())
	md, ok := metadata.FromOutgoingContext(authed)
	if !ok || len(md.Get("x-internal-auth")) != 1 || md.Get("x-internal-auth")[0] != "tok" {
		t.Fatalf("expected the token metadata, got %v", md)
	}

	plain := (&QueryClient{}).withAuth(context.Background())
	if md, ok := metadata.FromOutgoingContext(plain); ok && len(md.Get("x-internal-auth")) != 0 {
		t.Fatalf("expected no token metadata, got %v", md)
	}
}

type stubQueryServer struct {
	cryptov1.UnimplementedQueryServiceServer
}

func (stubQueryServer) ListSymbols(ctx context.Context, in *cryptov1.ListSymbolsRequest) (*cryptov1.ListSymbolsResponse, error) {
	return &cryptov1.ListSymbolsResponse{Symbols: []string{"BTCUSDT"}}, nil
}

func TestNewQueryClientDialsAndCloses(t *testing.T) {
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	server := grpc.NewServer()
	cryptov1.RegisterQueryServiceServer(server, stubQueryServer{})
	go func() { _ = server.Serve(listener) }()
	defer server.Stop()

	c, err := NewQueryClient(listener.Addr().String(), "token")
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = c.Close() }()

	symbols, err := c.ListSymbols(context.Background(), "tenant-1")
	if err != nil {
		t.Fatal(err)
	}
	if len(symbols) != 1 || symbols[0] != "BTCUSDT" {
		t.Fatalf("unexpected symbols: %v", symbols)
	}
}
