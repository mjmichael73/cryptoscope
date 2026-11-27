from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class AlertRuleOut(BaseModel):
    id: str
    tenant_id: str
    symbol: str
    comparator: str
    threshold: float
    status: str
    created_at: datetime
    updated_at: datetime
    interval: str = "1m"
    window_seconds: int | None = None
    cooldown_seconds: int = 300


class AlertTriggerOut(BaseModel):
    id: str
    tenant_id: str
    rule_id: str
    symbol: str
    comparator: str
    threshold: float
    current_value: float
    triggered_at: datetime
    acknowledged: bool
    interval: str = "1m"
    window_seconds: int | None = None


class HealthResponse(BaseModel):
    status: str


class BackfillRequest(BaseModel):
    """An admin's request to rebuild one series' persisted closes."""

    symbol: str = Field(min_length=1, max_length=32)
    interval: str = Field(default="1m", max_length=8)
    days: int = Field(default=7, ge=1, le=90)
    to_ms: int | None = Field(default=None, gt=0)


class BackfillJobOut(BaseModel):
    id: str
    tenant_id: str
    symbol: str
    interval: str
    from_ms: int
    to_ms: int
    status: str
    imported: int
    stored: int
    error: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
