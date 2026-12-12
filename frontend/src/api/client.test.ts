import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { client } from './client';
import { clearSession, saveSession } from '../auth/storage';

const response = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

beforeEach(() => {
  sessionStorage.clear();
  clearSession();
  vi.stubGlobal('fetch', vi.fn());
  vi.stubGlobal('crypto', { randomUUID: () => 'uuid-1' });
});
afterEach(() => vi.unstubAllGlobals());

describe('API client auth and management methods', () => {
  it('adds bearer and idempotency headers to a create request', async () => {
    saveSession({ accessToken: 'token-a', refreshToken: null, expiresAt: Date.now() + 60_000, idToken: null, username: 'mira' });
    vi.mocked(fetch).mockResolvedValue(response({ id: 'wl-1' }));
    await client.createWatchlist('Main', ['BTCUSDT']);
    const [, init] = vi.mocked(fetch).mock.calls[0];
    const headers = new Headers(init?.headers);
    expect(headers.get('Authorization')).toBe('Bearer token-a');
    expect(headers.get('Idempotency-Key')).toBe('uuid-1');
  });

  it('does not send an idempotency key on GET requests', async () => {
    vi.mocked(fetch).mockResolvedValue(response({ symbols: [] }));
    await client.listSymbols();
    const [, init] = vi.mocked(fetch).mock.calls[0];
    expect(new Headers(init?.headers).has('Idempotency-Key')).toBe(false);
  });

  it('refreshes once on 401 and retries with the new access token', async () => {
    saveSession({ accessToken: 'expired', refreshToken: 'refresh-me', expiresAt: Date.now() - 1000, idToken: null, username: 'mira' });
    const fetchMock = vi.mocked(fetch);
    fetchMock.mockResolvedValueOnce(response({ error: 'expired' }, 401)).mockResolvedValueOnce(response({ access_token: 'new-token', refresh_token: 'rotated', expires_in: 120 })).mockResolvedValueOnce(response({ symbols: ['BTCUSDT'] }));
    await expect(client.listSymbols()).resolves.toEqual({ symbols: ['BTCUSDT'] });
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(new Headers(fetchMock.mock.calls[2][1]?.headers).get('Authorization')).toBe('Bearer new-token');
  });

  it('clears session and signals login when refresh fails', async () => {
    saveSession({ accessToken: 'expired', refreshToken: 'dead', expiresAt: Date.now() - 1000, idToken: null, username: 'mira' });
    vi.mocked(fetch).mockResolvedValue(response({ error: 'expired' }, 401));
    const expired = vi.fn();
    window.addEventListener('cryptoscope:auth-expired', expired);
    await expect(client.listSymbols()).rejects.toThrow();
    expect(sessionStorage.getItem('cryptoscope.auth.access_token')).toBeNull();
    expect(expired).toHaveBeenCalledTimes(1);
    window.removeEventListener('cryptoscope:auth-expired', expired);
  });

  it('calls the new management endpoints with expected methods and payloads', async () => {
    vi.mocked(fetch)
      .mockResolvedValueOnce(response([]))
      .mockResolvedValueOnce(response({ id: 'wl-1' }))
      .mockResolvedValueOnce(response({ id: 'wl-1' }))
      .mockResolvedValueOnce(response({ deleted: 2 }))
      .mockResolvedValueOnce(response({ deleted: 1 }))
      .mockResolvedValueOnce(new Response(null, { status: 204 }));
    await client.listWatchlists();
    await client.getWatchlist('wl-1');
    await client.updateWatchlist('wl-1', 'New name', ['ETHUSDT']);
    await client.clearTriggers(true);
    await client.deleteAlertRule('rule-1');
    await client.deleteWatchlist('wl-1');
    const calls = vi.mocked(fetch).mock.calls;
    expect(calls.map(([url, init]) => `${init?.method ?? 'GET'} ${url}`)).toEqual([
      'GET /api/v1/watchlists',
      'GET /api/v1/watchlists/wl-1',
      'PUT /api/v1/watchlists/wl-1',
      'DELETE /api/v1/triggers?acknowledged_only=true',
      'DELETE /api/v1/alert-rules/rule-1',
      'DELETE /api/v1/watchlists/wl-1',
    ]);
    expect(JSON.parse(String(calls[2][1]?.body))).toEqual({ name: 'New name', symbols: ['ETHUSDT'] });
  });
});

import { loadSession } from '../auth/storage';

async function expectRequest(
  call: () => Promise<unknown>,
  path: string,
  method = 'GET',
  body?: unknown,
) {
  vi.mocked(fetch).mockResolvedValueOnce(response({}));
  await call();
  const calls = vi.mocked(fetch).mock.calls;
  const [url, init] = calls[calls.length - 1];
  expect(url).toBe(`/api${path}`);
  expect(init?.method ?? 'GET').toBe(method);
  if (body !== undefined) expect(JSON.parse(String(init?.body))).toEqual(body);
}

describe('API client request building', () => {
  it('builds candle queries with optional bounds', async () => {
    await expectRequest(() => client.getCandles('BTCUSDT', '5m'), '/v1/candles?symbol=BTCUSDT&interval=5m');
    await expectRequest(
      () => client.getCandles('BTCUSDT', '5m', 10, 20),
      '/v1/candles?symbol=BTCUSDT&interval=5m&from_ms=10&to_ms=20',
    );
  });

  it('builds indicator queries', async () => {
    await expectRequest(
      () => client.getIndicator('BTCUSDT', 'rsi', '1h', 14),
      '/v1/indicators?symbol=BTCUSDT&type=rsi&interval=1h&period=14',
    );
    await expectRequest(
      () => client.getIndicators('BTCUSDT', ['sma', 'ema'], '1m', 9),
      '/v1/indicators/batch?symbol=BTCUSDT&types=sma%2Cema&interval=1m&period=9',
    );
    await expectRequest(
      () => client.getLargePrints('BTCUSDT', 1000),
      '/v1/large-prints?symbol=BTCUSDT&min_notional=1000',
    );
  });

  it('builds screener and stream-token queries', async () => {
    await expectRequest(
      () => client.getScreener('1h', 7, 2),
      '/v1/screener?interval=1h&days=7&sigma=2',
    );
    await expectRequest(
      () => client.createStreamToken(['BTCUSDT', 'ETHUSDT'], '1m'),
      '/v1/candles/stream-token?symbols=BTCUSDT%2CETHUSDT&interval=1m',
      'POST',
    );
  });

  it('encodes resource ids in paths', async () => {
    await expectRequest(() => client.getWatchlist('a/b'), '/v1/watchlists/a%2Fb');
    await expectRequest(() => client.deleteWatchlist('a/b'), '/v1/watchlists/a%2Fb', 'DELETE');
    await expectRequest(() => client.cancelBacktestRun('run/1'), '/v1/backtests/run%2F1/cancel', 'POST');
    await expectRequest(
      () => client.cancelBackfillJob('job/1'),
      '/v1/admin/price-history/backfill/job%2F1/cancel',
      'POST',
    );
  });

  it('sends JSON bodies on writes', async () => {
    await expectRequest(
      () => client.updateWatchlist('wl-1', 'Main', ['BTCUSDT']),
      '/v1/watchlists/wl-1',
      'PUT',
      { name: 'Main', symbols: ['BTCUSDT'] },
    );
    await expectRequest(
      () => client.createAlertRule({ symbol: 'BTCUSDT', comparator: 'above', threshold: 1 }),
      '/v1/alert-rules',
      'POST',
      { symbol: 'BTCUSDT', comparator: 'above', threshold: 1 },
    );
    await expectRequest(
      () => client.saveNotificationSettings({
        quiet_hours_enabled: false,
        quiet_start_minute: 1320,
        quiet_end_minute: 420,
        timezone: 'UTC',
        digest_enabled: false,
        digest_hour: 8,
      }),
      '/v1/notification-settings',
      'PUT',
      {
        quiet_hours_enabled: false,
        quiet_start_minute: 1320,
        quiet_end_minute: 420,
        timezone: 'UTC',
        digest_enabled: false,
        digest_hour: 8,
      },
    );
    await expectRequest(
      () => client.setRuleChannels('rule-1', ['ch-1']),
      '/v1/alert-rules/rule-1/channels',
      'PUT',
      { channel_ids: ['ch-1'] },
    );
  });

  it('passes tenant and limit filters', async () => {
    await expectRequest(() => client.listAlertRules('tenant-1'), '/v1/alert-rules?tenant_id=tenant-1');
    await expectRequest(() => client.listTriggers('tenant-1', 5), '/v1/triggers?limit=5&tenant_id=tenant-1');
    await expectRequest(() => client.clearTriggers(true), '/v1/triggers?acknowledged_only=true', 'DELETE');
    await expectRequest(() => client.listBacktestRuns('rule-1', 3), '/v1/backtests?limit=3&rule_id=rule-1');
    await expectRequest(() => client.listBackfillJobs(7), '/v1/admin/price-history/backfill?limit=7');
  });

  it('covers the remaining endpoints', async () => {
    await expectRequest(() => client.health(), '/healthz');
    await expectRequest(() => client.alertHealth(), '/healthz/alert-service');
    await expectRequest(() => client.commandHealth(), '/healthz/command-service');
    await expectRequest(() => client.searchSymbols('btc', 10), '/v1/symbols/search?q=btc&limit=10');
    await expectRequest(() => client.searchAssets('btc'), '/v1/assets/search?q=btc');
    await expectRequest(
      () => client.searchAdminMarketPairs('btc'),
      '/v1/admin/market-pairs/search?q=btc',
    );
    await expectRequest(() => client.listAdminMarketSymbols(), '/v1/admin/market-symbols');
    await expectRequest(
      () => client.addAdminMarketSymbol('BTCUSDT'),
      '/v1/admin/market-symbols',
      'POST',
      { symbol: 'BTCUSDT' },
    );
    await expectRequest(
      () => client.createChartAnalysis({
        chart_id: 'c',
        symbol: 'BTCUSDT',
        interval: '1m',
        candles: [],
        indicators: {},
      }),
      '/v1/chart-analyses',
      'POST',
      { chart_id: 'c', symbol: 'BTCUSDT', interval: '1m', candles: [], indicators: {} },
    );
    await expectRequest(
      () => client.listChartAnalyses('c', 'BTCUSDT', '1m'),
      '/v1/chart-analyses?chart_id=c&symbol=BTCUSDT&interval=1m',
    );
    await expectRequest(() => client.listNotificationChannels(), '/v1/notification-channels');
    await expectRequest(
      () => client.createNotificationChannel({ name: 'ops', kind: 'slack', config: {}, secret: 's' }),
      '/v1/notification-channels',
      'POST',
      { name: 'ops', kind: 'slack', config: {}, secret: 's' },
    );
    await expectRequest(
      () => client.updateNotificationChannel('ch/1', { enabled: false }),
      '/v1/notification-channels/ch%2F1',
      'PATCH',
      { enabled: false },
    );
    await expectRequest(
      () => client.deleteNotificationChannel('ch/1'),
      '/v1/notification-channels/ch%2F1',
      'DELETE',
    );
    await expectRequest(() => client.getNotificationSettings(), '/v1/notification-settings');
    await expectRequest(() => client.getRuleChannels('rule-1'), '/v1/alert-rules/rule-1/channels');
    await expectRequest(() => client.listNotificationDeliveries(5), '/v1/notification-deliveries?limit=5');
    await expectRequest(() => client.listDeliveryAttempts(5), '/v1/notification-attempts?limit=5');
    await expectRequest(() => client.listNotificationDigests(5), '/v1/notification-digests?limit=5');
    await expectRequest(() => client.listAlertTemplates(), '/v1/alert-templates');
    await expectRequest(() => client.getAlertRule('rule-1'), '/v1/alert-rules/rule-1');
    await expectRequest(
      () => client.createBacktestRun('rule-1', 7),
      '/v1/alert-rules/rule-1/backtests',
      'POST',
      { days: 7 },
    );
    await expectRequest(() => client.getBacktestRun('run-1'), '/v1/backtests/run-1');
    await expectRequest(() => client.retryBacktestRun('run-1'), '/v1/backtests/run-1/retry', 'POST');
    await expectRequest(() => client.ackTrigger('trg-1'), '/v1/triggers/trg-1/ack', 'POST');
    await expectRequest(
      () => client.retryBackfillJob('job-1'),
      '/v1/admin/price-history/backfill/job-1/retry',
      'POST',
    );
  });

  it('exports candles as a blob', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(new Response('a,b', { status: 200 }));

    const blob = await client.exportCandles('BTCUSDT', '1m', 'csv');

    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(url).toBe('/api/v1/candles/export?symbol=BTCUSDT&interval=1m&format=csv');
    expect(new Headers(init?.headers).has('Idempotency-Key')).toBe(false);
    expect(blob.size).toBe(3);
  });

  it('throws when the export fails', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(new Response('', { status: 500 }));

    await expect(client.exportCandles('BTCUSDT', '1m', 'csv')).rejects.toThrow('Export failed: 500');
  });
});

describe('API client auth expiry', () => {
  it('expires the session without attempting a refresh when no refresh token exists', async () => {
    saveSession({
      accessToken: 'expired',
      refreshToken: null,
      expiresAt: Date.now() - 1000,
      idToken: null,
      username: 'mira',
    });
    const expired = vi.fn();
    window.addEventListener('cryptoscope:auth-expired', expired);
    vi.mocked(fetch).mockResolvedValue(response({ error: 'expired' }, 401));

    await expect(client.listSymbols()).rejects.toThrow();

    expect(vi.mocked(fetch)).toHaveBeenCalledTimes(1);
    expect(expired).toHaveBeenCalledTimes(1);
    expect(loadSession()).toBeNull();
    window.removeEventListener('cryptoscope:auth-expired', expired);
  });

  it('expires the session when the retry is unauthorized too', async () => {
    saveSession({
      accessToken: 'expired',
      refreshToken: 'refresh-me',
      expiresAt: Date.now() - 1000,
      idToken: null,
      username: 'mira',
    });
    const expired = vi.fn();
    window.addEventListener('cryptoscope:auth-expired', expired);
    vi.mocked(fetch)
      .mockResolvedValueOnce(response({ error: 'expired' }, 401))
      .mockResolvedValueOnce(response({ access_token: 'new-token', expires_in: 120 }))
      .mockResolvedValueOnce(response({ error: 'still expired' }, 401));

    await expect(client.listSymbols()).rejects.toThrow();

    expect(expired).toHaveBeenCalledTimes(1);
    expect(loadSession()).toBeNull();
    window.removeEventListener('cryptoscope:auth-expired', expired);
  });
});

describe('API client responses', () => {
  it('resolves undefined for 204', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(new Response(null, { status: 204 }));

    await expect(client.deleteWatchlist('wl-1')).resolves.toBeUndefined();
  });

  it('uses detail, error, or the status for failures', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(response({ detail: 'bad range' }, 422));
    await expect(client.listSymbols()).rejects.toThrow('bad range');

    vi.mocked(fetch).mockResolvedValueOnce(response({ error: 'boom' }, 400));
    await expect(client.listSymbols()).rejects.toThrow('boom');

    vi.mocked(fetch).mockResolvedValueOnce(new Response('oops', { status: 500, statusText: 'Server Error' }));
    await expect(client.listSymbols()).rejects.toThrow('Server Error');
  });
});

describe('API client transport errors', () => {
  it('propagates a network rejection', async () => {
    vi.mocked(fetch).mockRejectedValueOnce(new TypeError('network down'));

    await expect(client.listSymbols()).rejects.toThrow('network down');
  });
});
