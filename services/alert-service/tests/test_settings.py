"""Tests for alert-service settings, focused on the history windows."""

from __future__ import annotations

import pytest

from app.settings import Settings


def test_retention_defaults_to_a_week_of_1m_closes() -> None:
    settings = Settings()
    assert settings.price_history_maxlen == 480
    assert settings.price_history_retention_maxlen == 10080


def test_retention_must_cover_the_evaluation_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PRICE_HISTORY_MAXLEN", "480")
    monkeypatch.setenv("PRICE_HISTORY_RETENTION_MAXLEN", "100")

    with pytest.raises(ValueError, match="RETENTION"):
        Settings()


@pytest.mark.parametrize(
    ("dsn", "expected"),
    [
        ("postgres://u:p@h:5432/db", "postgresql+asyncpg://u:p@h:5432/db"),
        ("postgresql://u:p@h:5432/db", "postgresql+asyncpg://u:p@h:5432/db"),
        (
            "postgresql://u:p@h:5432/db?sslmode=require",
            "postgresql+asyncpg://u:p@h:5432/db",
        ),
        ("postgresql+asyncpg://u:p@h:5432/db", "postgresql+asyncpg://u:p@h:5432/db"),
    ],
)
def test_sqlalchemy_dsn_normalizes_libpq_urls(dsn, expected) -> None:
    from app.settings import Settings

    assert Settings(postgres_dsn=dsn).sqlalchemy_dsn == expected
