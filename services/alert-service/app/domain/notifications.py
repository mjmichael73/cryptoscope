"""Pure rules for notification routing, quiet hours and digests.

Delivery timing is decided here, away from the database and the network, so the
quiet-hours window and the digest schedule can be tested against fixed clocks.
Quiet hours never suppress trigger persistence; they only decide when (or in
which digest) an already persisted trigger is delivered.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

CHANNEL_KINDS = frozenset({"email", "slack", "telegram", "webhook", "discord"})

# Config keys that are safe to return to a client. Everything that grants
# access to a provider lives in the encrypted secret instead.
PUBLIC_CONFIG_KEYS: dict[str, frozenset[str]] = {
    "email": frozenset({"to"}),
    "slack": frozenset(),
    "telegram": frozenset({"chat_id"}),
    "webhook": frozenset(),
    "discord": frozenset(),
}


class NotificationConfigError(ValueError):
    """A channel or schedule option is invalid."""


def validate_channel_kind(kind: str) -> None:
    if kind not in CHANNEL_KINDS:
        raise NotificationConfigError(
            f"kind must be one of: {', '.join(sorted(CHANNEL_KINDS))}"
        )


def public_config(kind: str, config: dict[str, object] | None) -> dict[str, object]:
    """Keep only the non-secret fields for one channel kind."""
    validate_channel_kind(kind)
    allowed = PUBLIC_CONFIG_KEYS[kind]
    return {key: value for key, value in (config or {}).items() if key in allowed}


def validate_channel_config(kind: str, config: dict[str, object] | None) -> dict[str, object]:
    """Validate the non-secret shape of a channel configuration."""
    validate_channel_kind(kind)
    clean = public_config(kind, config)
    if kind == "email":
        recipients = clean.get("to")
        if not isinstance(recipients, list) or not recipients:
            raise NotificationConfigError("email channels need a non-empty 'to' list")
        if not all(isinstance(addr, str) and "@" in addr for addr in recipients):
            raise NotificationConfigError("every 'to' entry must be an email address")
        clean["to"] = [addr.strip() for addr in recipients]
    if kind == "telegram":
        chat_id = clean.get("chat_id")
        if not isinstance(chat_id, str) or not chat_id.strip():
            raise NotificationConfigError("telegram channels need a 'chat_id'")
        clean["chat_id"] = chat_id.strip()
    return clean


def channel_needs_secret(kind: str) -> bool:
    return kind in {"slack", "telegram", "webhook", "discord"}


@dataclass(frozen=True)
class QuietHours:
    enabled: bool = False
    start_minute: int = 22 * 60
    end_minute: int = 7 * 60
    timezone: str = "UTC"

    def __post_init__(self) -> None:
        if not 0 <= self.start_minute < 1440:
            raise NotificationConfigError("quiet_start_minute must be 0..1439")
        if not 0 <= self.end_minute < 1440:
            raise NotificationConfigError("quiet_end_minute must be 0..1439")
        self._zone()

    def _zone(self) -> ZoneInfo:
        try:
            return ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise NotificationConfigError(f"unknown timezone: {self.timezone}") from exc

    def _minute_of_day(self, now: datetime) -> int:
        local = now.astimezone(self._zone())
        return local.hour * 60 + local.minute

    def contains(self, now: datetime) -> bool:
        if not self.enabled or self.start_minute == self.end_minute:
            return False
        minute = self._minute_of_day(now)
        if self.start_minute < self.end_minute:
            return self.start_minute <= minute < self.end_minute
        # Window crosses midnight, e.g. 22:00 -> 07:00.
        return minute >= self.start_minute or minute < self.end_minute

    def next_end(self, now: datetime) -> datetime:
        """The next moment delivery may resume, in UTC.

        Returns ``now`` when the clock is already outside the window.
        """
        if not self.contains(now):
            return now.astimezone(UTC)
        local = now.astimezone(self._zone())
        end_hour, end_minute = divmod(self.end_minute, 60)
        end = local.replace(hour=end_hour, minute=end_minute, second=0, microsecond=0)
        if end <= local:
            end += timedelta(days=1)
        return end.astimezone(UTC)


@dataclass(frozen=True)
class DigestSchedule:
    enabled: bool = False
    hour: int = 8
    timezone: str = "UTC"

    def __post_init__(self) -> None:
        if not 0 <= self.hour <= 23:
            raise NotificationConfigError("digest_hour must be 0..23")
        QuietHours(timezone=self.timezone)  # validate the zone once

    def next_run(self, now: datetime) -> datetime:
        zone = ZoneInfo(self.timezone)
        local = now.astimezone(zone)
        run = local.replace(hour=self.hour, minute=0, second=0, microsecond=0)
        if run <= local:
            run += timedelta(days=1)
        return run.astimezone(UTC)
