from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.api.schemas import CreateAlertRuleRequest, ImportAlertRulesRequest
from app.domain.commands import CreateAlertRule
from app.domain.service import CommandService
from tests.conftest import TENANT_ID


class TestAlertRuleImport:
    async def test_import_creates_rules_and_is_idempotent(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        cmd = CreateAlertRule(
            tenant_id=TENANT_ID,
            idempotency_key="rule-1",
            symbol="BTCUSDT",
            symbol_b=None,
            comparator="above",
            threshold=100.0,
            interval="1m",
            window_seconds=None,
            cooldown_seconds=300,
            expression=None,
            paper_action=None,
            paper_portfolio_id=None,
        )
        # baseline create works
        await service.create_alert_rule(cmd)
        assert len(repo.alert_rules) == 1

        # import via route-level schema shape exercised through service create loop behavior
        req = ImportAlertRulesRequest(
            rules=[
                CreateAlertRuleRequest(symbol="ETHUSDT", comparator="above", threshold=10),
                CreateAlertRuleRequest(symbol="ETHUSDT", comparator="above", threshold=10),
            ]
        )
        # simulate route logic: fingerprint dedupe within request
        import hashlib
        import json
        ids = []
        seen = set()
        for index, rule in enumerate(req.rules):
            fingerprint = hashlib.sha256(json.dumps(rule.model_dump(mode="json"), sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]
            if fingerprint in seen:
                continue
            seen.add(fingerprint)
            ids.append(await service.create_alert_rule(CreateAlertRule(
                tenant_id=TENANT_ID,
                idempotency_key=f"import:{index}:{fingerprint}",
                symbol=rule.symbol,
                symbol_b=rule.symbol_b,
                comparator=rule.comparator,
                threshold=rule.threshold,
                interval=rule.interval,
                window_seconds=rule.window_seconds,
                cooldown_seconds=rule.cooldown_seconds,
                expression=rule.expression,
                paper_action=rule.paper_action,
                paper_portfolio_id=rule.paper_portfolio_id,
            )))
        assert len(ids) == 1
        assert len(repo.alert_rules) == 2

    async def test_import_rejects_invalid_rule_payload(self) -> None:
        with pytest.raises(ValidationError):
            ImportAlertRulesRequest(rules=[CreateAlertRuleRequest(symbol="BTCUSDT", comparator="nope", threshold=1)])  # type: ignore[arg-type]
