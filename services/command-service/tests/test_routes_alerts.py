"""Route tests for alert templates and alert-rule writes."""

from __future__ import annotations

from httpx import AsyncClient
from sqlalchemy import func, select

from app.domain.models import AlertRule, ProcessedCommand

TENANT = "11111111-2222-3333-4444-555555555555"
HEADERS = {"X-Tenant-Id": TENANT}
RULE = {"symbol": "BTCUSDT", "comparator": "above", "threshold": 100.0}


def _headers(key: str = "rule-key") -> dict[str, str]:
    return {**HEADERS, "Idempotency-Key": key}


async def test_alert_templates_are_listed(client: AsyncClient) -> None:
    resp = await client.get("/v1/alert-templates")

    assert resp.status_code == 200
    templates = resp.json()
    assert templates
    assert all(template["id"] and template["comparator"] for template in templates)


async def test_create_alert_rule_returns_201_and_publishes(client, app, db) -> None:
    resp = await client.post("/v1/alert-rules", headers=_headers(), json=RULE)

    assert resp.status_code == 201
    rule_id = resp.json()["id"]
    async with db[0]() as session:
        rule = await session.get(AlertRule, rule_id)
        assert rule is not None
        assert rule.symbol == "BTCUSDT"
        assert rule.tenant_id == TENANT
    assert [event.event_type for event in app.state.publisher.published] == [
        "alert_rule_created"
    ]


async def test_create_alert_rule_is_idempotent(client, db) -> None:
    first = await client.post("/v1/alert-rules", headers=_headers(), json=RULE)
    second = await client.post("/v1/alert-rules", headers=_headers(), json=RULE)

    assert first.status_code == second.status_code == 201
    assert first.json()["id"] == second.json()["id"]
    async with db[0]() as session:
        rules = await session.scalar(select(func.count()).select_from(AlertRule))
        commands = await session.scalar(
            select(func.count()).select_from(ProcessedCommand)
        )
    assert (rules, commands) == (1, 1)


async def test_create_alert_rule_rejects_invalid_params(client: AsyncClient) -> None:
    resp = await client.post(
        "/v1/alert-rules",
        headers=_headers(),
        json={"symbol": "BTCUSDT", "comparator": "spread_above", "threshold": 1.0},
    )

    assert resp.status_code == 422
    assert resp.json() == {"detail": "spread_above requires symbol_b"}


async def test_create_alert_rule_requires_idempotency_key(client: AsyncClient) -> None:
    resp = await client.post("/v1/alert-rules", headers=HEADERS, json=RULE)

    assert resp.status_code == 400
    assert resp.json() == {"detail": "missing Idempotency-Key header"}


async def test_alert_rule_routes_require_tenant(client: AsyncClient) -> None:
    resp = await client.post(
        "/v1/alert-rules", headers={"Idempotency-Key": "k"}, json=RULE
    )

    assert resp.status_code == 401
    assert resp.json() == {"detail": "missing tenant identity"}

async def test_pause_and_resume_alert_rule(client, db) -> None:
    created = await client.post("/v1/alert-rules", headers=_headers("pause-1"), json=RULE)
    rule_id = created.json()["id"]

    paused = await client.patch(f"/v1/alert-rules/{rule_id}", headers=HEADERS, json={"status": "paused"})
    assert paused.status_code == 200
    assert paused.json() == {"id": rule_id, "status": "paused", "snoozed_until": None}

    async with db[0]() as session:
        rule = await session.get(AlertRule, rule_id)
        assert rule is not None
        assert rule.status == "paused"
        assert rule.snoozed_until is None

    resumed = await client.patch(f"/v1/alert-rules/{rule_id}", headers=HEADERS, json={"status": "active"})
    assert resumed.status_code == 200
    assert resumed.json()["status"] == "active"
    assert resumed.json()["snoozed_until"] is None


async def test_pause_rejects_invalid_status(client) -> None:
    created = await client.post("/v1/alert-rules", headers=_headers("pause-bad"), json=RULE)
    rule_id = created.json()["id"]

    resp = await client.patch(f"/v1/alert-rules/{rule_id}", headers=HEADERS, json={"status": "deleted"})
    assert resp.status_code == 422


async def test_pause_requires_tenant_and_ownership(client) -> None:
    created = await client.post("/v1/alert-rules", headers=_headers("pause-own"), json=RULE)
    rule_id = created.json()["id"]

    no_tenant = await client.patch(f"/v1/alert-rules/{rule_id}", json={"status": "paused"})
    assert no_tenant.status_code == 401

    other = {**HEADERS, "X-Tenant-Id": "99999999-2222-3333-4444-555555555555"}
    missing = await client.patch(f"/v1/alert-rules/{rule_id}", headers=other, json={"status": "paused"})
    assert missing.status_code == 404


async def test_snooze_and_unsnooze_alert_rule(client, db) -> None:
    created = await client.post("/v1/alert-rules", headers=_headers("snooze-1"), json=RULE)
    rule_id = created.json()["id"]

    snoozed = await client.patch(
        f"/v1/alert-rules/{rule_id}",
        headers=HEADERS,
        json={"status": "paused", "snooze_seconds": 3600},
    )
    assert snoozed.status_code == 200
    body = snoozed.json()
    assert body["id"] == rule_id
    # snooze keeps the rule active (auto-resume) but records snoozed_until
    assert body["status"] == "active"
    assert body["snoozed_until"] is not None

    async with db[0]() as session:
        rule = await session.get(AlertRule, rule_id)
        assert rule is not None
        assert rule.status == "active"
        assert rule.snoozed_until is not None

    resumed = await client.patch(f"/v1/alert-rules/{rule_id}", headers=HEADERS, json={"status": "active"})
    assert resumed.status_code == 200
    assert resumed.json()["status"] == "active"
    assert resumed.json()["snoozed_until"] is None

    async with db[0]() as session:
        rule = await session.get(AlertRule, rule_id)
        assert rule is not None
        assert rule.snoozed_until is None


async def test_cannot_resume_deleted_rule(client) -> None:
    created = await client.post("/v1/alert-rules", headers=_headers("pause-del"), json=RULE)
    rule_id = created.json()["id"]
    deleted = await client.delete(f"/v1/alert-rules/{rule_id}", headers=HEADERS)
    assert deleted.status_code == 204

    resp = await client.patch(f"/v1/alert-rules/{rule_id}", headers=HEADERS, json={"status": "active"})
    assert resp.status_code == 404

async def test_duplicate_alert_rule_creates_new_active_copy(client, app, db) -> None:
    created = await client.post("/v1/alert-rules", headers=_headers("dup-src"), json=RULE)
    rule_id = created.json()["id"]

    resp = await client.post(
        f"/v1/alert-rules/{rule_id}/duplicate",
        headers=_headers("dup-1"),
    )
    assert resp.status_code == 201
    new_id = resp.json()["id"]
    assert new_id != rule_id

    async with db[0]() as session:
        source = await session.get(AlertRule, rule_id)
        copy = await session.get(AlertRule, new_id)
        assert source is not None and copy is not None
        assert copy.tenant_id == source.tenant_id
        assert copy.symbol == source.symbol
        assert copy.comparator == source.comparator
        assert copy.threshold == source.threshold
        assert copy.status == "active"
    assert "alert_rule_created" in [e.event_type for e in app.state.publisher.published]


async def test_duplicate_alert_rule_is_idempotent(client, db) -> None:
    created = await client.post("/v1/alert-rules", headers=_headers("dup-src2"), json=RULE)
    rule_id = created.json()["id"]
    headers = _headers("dup-idem")

    first = await client.post(f"/v1/alert-rules/{rule_id}/duplicate", headers=headers)
    second = await client.post(f"/v1/alert-rules/{rule_id}/duplicate", headers=headers)
    assert first.status_code == second.status_code == 201
    assert first.json()["id"] == second.json()["id"]


async def test_duplicate_alert_rule_requires_tenant_and_ownership(client) -> None:
    created = await client.post("/v1/alert-rules", headers=_headers("dup-own"), json=RULE)
    rule_id = created.json()["id"]

    no_tenant = await client.post(f"/v1/alert-rules/{rule_id}/duplicate", headers={"Idempotency-Key": "x"})
    assert no_tenant.status_code == 401

    other = {"X-Tenant-Id": "99999999-2222-3333-4444-555555555555", "Idempotency-Key": "x"}
    missing = await client.post(f"/v1/alert-rules/{rule_id}/duplicate", headers=other)
    assert missing.status_code == 404


async def test_bulk_status_pauses_and_resumes_owned_rules(client, db) -> None:
    r1 = (await client.post("/v1/alert-rules", headers=_headers("bulk-1"), json=RULE)).json()["id"]
    r2 = (await client.post("/v1/alert-rules", headers=_headers("bulk-2"), json={**RULE, "symbol": "ETHUSDT"})).json()["id"]

    resp = await client.post(
        "/v1/alert-rules/bulk-status",
        headers={"X-Tenant-Id": TENANT},
        json={"rule_ids": [r1, r2, "missing-id"], "status": "paused"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert set(body["updated"]) == {r1, r2}
    assert body["skipped"] == ["missing-id"]

    async with db[0]() as session:
        a = await session.get(AlertRule, r1)
        b = await session.get(AlertRule, r2)
        assert a.status == "paused"
        assert b.status == "paused"

    resp2 = await client.post(
        "/v1/alert-rules/bulk-status",
        headers={"X-Tenant-Id": TENANT},
        json={"rule_ids": [r1], "status": "active"},
    )
    assert resp2.status_code == 200
    assert resp2.json()["updated"] == [r1]


async def test_bulk_delete_soft_deletes_owned_rules(client, db) -> None:
    r1 = (await client.post("/v1/alert-rules", headers=_headers("bdel-1"), json=RULE)).json()["id"]
    r2 = (await client.post("/v1/alert-rules", headers=_headers("bdel-2"), json={**RULE, "symbol": "ETHUSDT"})).json()["id"]

    resp = await client.post(
        "/v1/alert-rules/bulk-delete",
        headers={"X-Tenant-Id": TENANT},
        json={"rule_ids": [r1, r2, "missing-id"]},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert set(body["deleted"]) == {r1, r2}
    assert body["skipped"] == ["missing-id"]

    async with db[0]() as session:
        a = await session.get(AlertRule, r1)
        b = await session.get(AlertRule, r2)
        assert a.status == "deleted"
        assert b.status == "deleted"

    # idempotent: already deleted -> skipped
    resp2 = await client.post(
        "/v1/alert-rules/bulk-delete",
        headers={"X-Tenant-Id": TENANT},
        json={"rule_ids": [r1]},
    )
    assert resp2.status_code == 200
    assert resp2.json() == {"deleted": [], "skipped": [r1]}


async def test_bulk_snooze_snoozes_owned_rules(client, db) -> None:
    r1 = (await client.post("/v1/alert-rules", headers=_headers("bsnz-1"), json=RULE)).json()["id"]
    r2 = (await client.post("/v1/alert-rules", headers=_headers("bsnz-2"), json={**RULE, "symbol": "ETHUSDT"})).json()["id"]

    resp = await client.post(
        "/v1/alert-rules/bulk-snooze",
        headers={"X-Tenant-Id": TENANT},
        json={"rule_ids": [r1, r2, "missing-id"], "snooze_seconds": 3600},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert set(body["updated"]) == {r1, r2}
    assert body["skipped"] == ["missing-id"]

    async with db[0]() as session:
        a = await session.get(AlertRule, r1)
        b = await session.get(AlertRule, r2)
        assert a.status == "active"
        assert a.snoozed_until is not None
        assert b.status == "active"
        assert b.snoozed_until is not None
