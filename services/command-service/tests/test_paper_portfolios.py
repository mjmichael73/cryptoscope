"""Route tests for paper portfolio rename."""

from __future__ import annotations

from httpx import AsyncClient

DEMO_TENANT = "11111111-2222-3333-4444-555555555555"
OTHER_TENANT = "22222222-2222-2222-2222-222222222222"
HEADERS = {"X-Tenant-Id": DEMO_TENANT, "X-Tenant-Slug": "demo"}


async def test_rename_paper_portfolio(client: AsyncClient) -> None:
    s = await client.post(
        "/v1/strategies",
        headers={**HEADERS, "Idempotency-Key": "pp-s1"},
        json={
            "name": "S1",
            "symbol": "BTCUSDT",
            "interval": "1m",
            "entry_expression": {
                "type": "condition",
                "symbol": "BTCUSDT",
                "comparator": "above",
                "threshold": 1,
            },
            "exit_expression": {
                "type": "condition",
                "symbol": "BTCUSDT",
                "comparator": "below",
                "threshold": 0,
            },
            "position_size": 1.0,
        },
    )
    assert s.status_code == 201
    sid = s.json()["id"]

    p = await client.post(
        "/v1/paper-portfolios",
        headers={**HEADERS, "Idempotency-Key": "pp-p1"},
        json={"strategy_id": sid, "initial_equity": 1000},
    )
    assert p.status_code == 201
    pid = p.json()["id"]

    r = await client.patch(f"/v1/paper-portfolios/{pid}", headers=HEADERS, json={"name": "My Portfolio"})
    assert r.status_code == 200
    body = r.json()
    assert body["name"] == "My Portfolio"
    assert body["id"] == pid

    other = {"X-Tenant-Id": OTHER_TENANT, "X-Tenant-Slug": "other"}
    r2 = await client.patch(f"/v1/paper-portfolios/{pid}", headers=other, json={"name": "Nope"})
    assert r2.status_code == 404

    r3 = await client.patch(f"/v1/paper-portfolios/{pid}", headers=HEADERS, json={"name": "  "})
    assert r3.status_code == 422
