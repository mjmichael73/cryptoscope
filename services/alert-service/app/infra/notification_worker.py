"""Outbox worker: the only place notifications touch the network.

The alert engine writes trigger rows and outbox rows; this worker delivers
them. Quiet hours defer a delivery to the end of the window, or hold it for the
tenant's digest when digests are enabled. Every attempt is recorded so a broken
channel is visible in the API instead of only in logs.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.notifications import DigestSchedule, QuietHours
from app.infra.db import NotificationChannelModel
from app.infra.notification_store import (
    MAX_DELIVERY_ATTEMPTS,
    STATUS_CANCELLED,
    STATUS_DIGEST_PENDING,
    STATUS_FAILED,
    STATUS_PENDING,
    STATUS_SENT,
    claim_next_delivery,
    digest_targets,
    digest_triggers,
    finish_delivery,
    get_channel,
    get_settings,
    hold_for_digest,
    record_attempt,
    record_digest,
)
from app.infra.notify import (
    DigestPayload,
    DiscordChannel,
    EmailChannel,
    NotificationChannel,
    NotificationDispatcher,
    SlackWebhookChannel,
    TelegramChannel,
    TriggerPayload,
    WebhookChannel,
)
from app.infra.secrets import SecretBox
from app.settings import Settings

SessionFactory = async_sessionmaker[AsyncSession]


class NotificationWorker:
    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        settings: Settings,
        logger: Any,
        dispatcher: NotificationDispatcher,
        box: SecretBox,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings
        self._logger = logger
        self._dispatcher = dispatcher
        self._box = box

    async def run(self) -> None:
        while True:
            try:
                delivered = await self.deliver_one()
                await self.send_due_digests()
                if not delivered:
                    await asyncio.sleep(self._settings.notification_poll_interval_seconds)
            except asyncio.CancelledError:
                raise
            except Exception:
                self._logger.exception("notification worker iteration failed")
                await asyncio.sleep(self._settings.notification_poll_interval_seconds)

    async def deliver_one(self, *, now: datetime | None = None) -> bool:
        now = now or datetime.now(UTC)
        row = await claim_next_delivery(self._session_factory, now=now)
        if row is None:
            return False

        payload = TriggerPayload(**row.payload)
        if row.channel_id is None:
            await self._deliver_legacy(row, payload)
            return True

        channel = await get_channel(self._session_factory, row.tenant_id, row.channel_id)
        if channel is None or not channel.enabled:
            await finish_delivery(
                self._session_factory,
                outbox_id=row.id,
                status=STATUS_CANCELLED,
                error="channel is missing or disabled",
            )
            return True

        settings = await get_settings(self._session_factory, row.tenant_id)
        quiet = QuietHours(
            enabled=settings.quiet_hours_enabled,
            start_minute=settings.quiet_start_minute,
            end_minute=settings.quiet_end_minute,
            timezone=settings.timezone,
        )
        if quiet.contains(now):
            if settings.digest_enabled:
                schedule = DigestSchedule(
                    enabled=True, hour=settings.digest_hour, timezone=settings.timezone
                )
                await finish_delivery(
                    self._session_factory,
                    outbox_id=row.id,
                    status=STATUS_DIGEST_PENDING,
                    next_attempt_at=schedule.next_run(now),
                )
                await record_attempt(
                    self._session_factory,
                    outbox_id=row.id,
                    tenant_id=row.tenant_id,
                    attempt=row.attempts,
                    status="held_for_digest",
                )
            else:
                await finish_delivery(
                    self._session_factory,
                    outbox_id=row.id,
                    status=STATUS_PENDING,
                    next_attempt_at=quiet.next_end(now),
                )
                await record_attempt(
                    self._session_factory,
                    outbox_id=row.id,
                    tenant_id=row.tenant_id,
                    attempt=row.attempts,
                    status="deferred",
                )
            return True

        await self._send(row, channel, payload)
        return True

    async def _deliver_legacy(self, row: Any, payload: TriggerPayload) -> None:
        """A rule without routes keeps using the process-wide env channels."""
        error: str | None = None
        try:
            results = self._dispatcher.dispatch(payload)
        except Exception as exc:  # the dispatcher normally swallows channel errors
            self._logger.exception("legacy notification dispatch failed")
            results = {}
            error = str(exc)
        else:
            error = None
        if results and all(results.values()):
            status = STATUS_SENT
        elif results:
            status = STATUS_FAILED
            error = error or "one or more environment channels failed"
        else:
            status = STATUS_CANCELLED
            error = error or "no environment notification channels are configured"
        await finish_delivery(
            self._session_factory,
            outbox_id=row.id,
            status=status,
            error=error,
            attempts=row.attempts + 1,
        )
        await record_attempt(
            self._session_factory,
            outbox_id=row.id,
            tenant_id=row.tenant_id,
            attempt=row.attempts + 1,
            status=status,
            error=error,
        )

    async def _send(
        self, row: Any, model: NotificationChannelModel, payload: TriggerPayload
    ) -> None:
        attempt = row.attempts + 1
        try:
            channel = self.build_channel(model)
            ok = channel.send(payload) if channel is not None else False
            error = None if ok else "channel rejected the notification"
        except Exception as exc:  # decryption or provider construction failure
            self._logger.exception("could not build or send the notification channel")
            ok = False
            error = str(exc)

        if ok:
            await finish_delivery(
                self._session_factory,
                outbox_id=row.id,
                status=STATUS_SENT,
                attempts=attempt,
            )
            await record_attempt(
                self._session_factory,
                outbox_id=row.id,
                tenant_id=row.tenant_id,
                attempt=attempt,
                status=STATUS_SENT,
            )
            return

        terminal = attempt >= MAX_DELIVERY_ATTEMPTS
        await finish_delivery(
            self._session_factory,
            outbox_id=row.id,
            status=STATUS_FAILED if terminal else STATUS_PENDING,
            error=error,
            attempts=attempt,
            next_attempt_at=(
                None
                if terminal
                else datetime.now(UTC) + timedelta(seconds=60 * 2 ** (attempt - 1))
            ),
        )
        await record_attempt(
            self._session_factory,
            outbox_id=row.id,
            tenant_id=row.tenant_id,
            attempt=attempt,
            status=STATUS_FAILED,
            error=error,
        )
        self._logger.warning(
            "notification delivery failed",
            channel_id=row.channel_id,
            outbox_id=row.id,
            attempt=attempt,
            terminal=terminal,
        )

    def build_channel(self, model: NotificationChannelModel) -> NotificationChannel | None:
        """Build a provider client from public config plus the decrypted secret."""
        config = model.config or {}
        secret = self._box.decrypt(model.secret) if model.secret else ""
        if model.kind == "email":
            if not (self._settings.smtp_host and self._settings.smtp_from):
                raise ValueError("SMTP is not configured for email channels")
            recipients = config.get("to") or []
            if not recipients:
                raise ValueError("email channel has no recipients")
            return EmailChannel(
                smtp_host=self._settings.smtp_host,
                smtp_port=self._settings.smtp_port,
                username=self._settings.smtp_username,
                password=self._settings.smtp_password,
                from_addr=self._settings.smtp_from,
                to_addrs=list(recipients),
            )
        if model.kind == "slack":
            return SlackWebhookChannel(secret)
        if model.kind == "discord":
            return DiscordChannel(secret)
        if model.kind == "telegram":
            return TelegramChannel(bot_token=secret, chat_id=str(config.get("chat_id", "")))
        if model.kind == "webhook":
            return WebhookChannel(secret)
        raise ValueError(f"unsupported notification channel kind: {model.kind}")

    async def send_market_digest(self, tenant_id: str, text: str) -> bool:
        """Send one rendered market digest through every enabled tenant channel.

        Returns True when at least one channel accepted it. A channel failure
        is logged and skipped, so one broken provider does not block the rest;
        the stored report remains downloadable either way.
        """
        digest = DigestPayload(
            tenant_id=tenant_id,
            digest_date=datetime.now(UTC).date().isoformat(),
            triggers=[],
            market_summary=text,
        )
        async with self._session_factory() as session:
            models = list(
                (
                    await session.execute(
                        select(NotificationChannelModel).where(
                            NotificationChannelModel.tenant_id == tenant_id,
                            NotificationChannelModel.enabled.is_(True),
                        )
                    )
                )
                .scalars()
                .all()
            )

        sent = False
        for model in models:
            try:
                channel = self.build_channel(model)
                if channel is not None and channel.send_digest(digest):
                    sent = True
            except Exception:
                self._logger.exception(
                    "market digest send failed",
                    tenant_id=tenant_id,
                    channel_id=model.id,
                )
        return sent

    async def send_due_digests(self, *, now: datetime | None = None) -> int:
        now = now or datetime.now(UTC)
        sent = 0
        for tenant_id, channel_id in await digest_targets(self._session_factory):
            settings = await get_settings(self._session_factory, tenant_id)
            if not settings.digest_enabled:
                continue
            schedule = DigestSchedule(
                enabled=True, hour=settings.digest_hour, timezone=settings.timezone
            )
            zone = schedule.timezone
            from zoneinfo import ZoneInfo

            local_now = now.astimezone(ZoneInfo(zone))
            if local_now.hour != settings.digest_hour:
                continue

            rows = await hold_for_digest(
                self._session_factory, channel_id=channel_id, tenant_id=tenant_id
            )
            trigger_ids = [row.trigger_id for row in rows]
            triggers = await digest_triggers(
                self._session_factory, tenant_id=tenant_id, trigger_ids=trigger_ids
            )
            digest = DigestPayload(
                tenant_id=tenant_id,
                digest_date=local_now.date().isoformat(),
                triggers=[_trigger_payload(trigger) for trigger in triggers],
            )
            model = await get_channel(self._session_factory, tenant_id, channel_id)
            if model is None:
                continue
            error: str | None = None
            try:
                channel = self.build_channel(model)
                ok = channel.send_digest(digest) if channel is not None else False
                if not ok:
                    error = "channel rejected the digest"
            except Exception as exc:
                self._logger.exception(
                    "notification digest send failed",
                    tenant_id=tenant_id,
                    channel_id=channel_id,
                )
                ok = False
                error = str(exc)

            recorded = await record_digest(
                self._session_factory,
                tenant_id=tenant_id,
                channel_id=channel_id,
                digest_date=digest.digest_date,
                trigger_ids=trigger_ids,
                status=STATUS_SENT if ok else STATUS_FAILED,
                error=error,
            )
            if not recorded:
                continue

            for row in rows:
                await finish_delivery(
                    self._session_factory,
                    outbox_id=row.id,
                    status=STATUS_SENT if ok else STATUS_FAILED,
                    error=error,
                    attempts=row.attempts + 1,
                )
                await record_attempt(
                    self._session_factory,
                    outbox_id=row.id,
                    tenant_id=tenant_id,
                    attempt=row.attempts + 1,
                    status="digest_sent" if ok else "digest_failed",
                    error=error,
                )
            if ok:
                sent += 1
                self._logger.info(
                    "notification digest sent", tenant_id=tenant_id, channel_id=channel_id
                )
        return sent


def _trigger_payload(trigger: Any) -> TriggerPayload:
    return TriggerPayload(
        trigger_id=trigger.id,
        tenant_id=trigger.tenant_id,
        rule_id=trigger.rule_id,
        symbol=trigger.symbol,
        comparator=trigger.comparator,
        threshold=trigger.threshold,
        current_value=trigger.current_value,
        triggered_at=trigger.triggered_at.isoformat(),
        interval=trigger.interval,
        window_seconds=trigger.window_seconds,
    )
