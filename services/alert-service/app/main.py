from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import Any

import httpx
from cryptoscope_shared.internal_auth import InternalAuthMiddleware
from cryptoscope_shared.kafka import JsonConsumer, JsonProducer
from cryptoscope_shared.logging import configure_logging
from cryptoscope_shared.tracing import setup_tracing
from fastapi import FastAPI
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

from app.api.routes import router
from app.infra.backfill import BackfillWorker
from app.infra.backtest_worker import BacktestWorker
from app.infra.optimization_worker import OptimizationWorker
from app.infra.consumer import AlertEngine
from app.infra.db import build_engine, build_session_factory
from app.infra.derivatives_store import DerivativePoller
from app.infra.history import PriceHistory
from app.infra.history_store import load_recent
from app.infra.imbalance_history import ImbalanceHistory
from app.infra.imbalance_store import load_recent as load_recent_imbalances
from app.infra.liquidation_history import LiquidationHistory
from app.infra.liquidation_store import load_recent as load_recent_liquidations
from app.infra.large_print_history import LargePrintHistory
from app.infra.large_print_store import load_recent as load_recent_large_prints
from app.infra.market_digest_store import MarketDigestWorker
from app.infra.notification_worker import NotificationWorker
from app.infra.notify import (
    EmailChannel,
    NotificationDispatcher,
    SlackWebhookChannel,
    TelegramChannel,
    WebhookChannel,
)
from app.infra.paper_store import PaperTrader
from app.infra.secrets import SecretBox
from app.settings import Settings


@asynccontextmanager
async def lifespan(app: FastAPI) -> Any:
    settings: Settings = app.state.settings
    logger = configure_logging(settings.service_name, settings.log_level)
    setup_tracing(settings.service_name, settings.otel_namespace, settings.otel_endpoint)

    engine = build_engine(settings.sqlalchemy_dsn)
    app.state.session_factory = build_session_factory(engine)

    consumer = JsonConsumer(
        settings.kafka_broker_list,
        settings.events_topic,
        "alert-service",
        **settings.kafka_client_options,
    )
    await consumer.start()

    producer = JsonProducer(settings.kafka_broker_list, **settings.kafka_client_options)
    await producer.start()

    dispatcher = _build_dispatcher(settings)
    if dispatcher._channels:
        logger.info("notification channels enabled", count=len(dispatcher._channels))
    else:
        logger.info("no notification channels configured")

    # Hydrate the comparator windows from PostgreSQL so a restart does not lose
    # the closes percent-change and RSI rules depend on. If the table is not
    # reachable the service still runs, but with a documented warm-up.
    history = PriceHistory(
        maxlen=settings.price_history_retention_maxlen,
        eval_maxlen=settings.price_history_maxlen,
    )
    try:
        rows = await load_recent(
            app.state.session_factory, settings.price_history_retention_maxlen
        )
        history.restore(rows)
        logger.info("price history restored", closes=len(rows))
    except Exception:
        logger.exception("failed to restore price history, starting warm")
    app.state.price_history = history

    # Forced orders behind the liquidation comparators, restored the same way
    # so a restart keeps the rolling window instead of starting empty.
    liquidations = LiquidationHistory(maxlen=settings.liquidation_history_maxlen)
    try:
        liquidation_rows = await load_recent_liquidations(
            app.state.session_factory, settings.liquidation_history_maxlen
        )
        liquidations.restore(liquidation_rows)
        logger.info("liquidation history restored", orders=len(liquidation_rows))
    except Exception:
        logger.exception("failed to restore liquidation history, starting warm")
    app.state.liquidation_history = liquidations

    # Depth imbalance behind the book-imbalance comparators, restored the same
    # way so the newest value survives a restart.
    imbalances = ImbalanceHistory(maxlen=settings.imbalance_history_maxlen)
    try:
        imbalance_rows = await load_recent_imbalances(
            app.state.session_factory, settings.imbalance_history_maxlen
        )
        imbalances.restore(imbalance_rows)
        logger.info("imbalance history restored", snapshots=len(imbalance_rows))
    except Exception:
        logger.exception("failed to restore imbalance history, starting warm")
    app.state.imbalance_history = imbalances

    # Large prints behind the large-print comparators, restored the same way
    # so a restart keeps the rolling window instead of starting empty.
    large_prints = LargePrintHistory(maxlen=settings.large_print_history_maxlen)
    try:
        large_print_rows = await load_recent_large_prints(
            app.state.session_factory, settings.large_print_history_maxlen
        )
        large_prints.restore(large_print_rows)
        logger.info("large-print history restored", prints=len(large_print_rows))
    except Exception:
        logger.exception("failed to restore large-print history, starting warm")
    app.state.large_print_history = large_prints

    # Paper portfolios follow saved strategies on the same candle stream; the
    # loop persists positions and fills so an open trade survives a restart.
    paper_trader = PaperTrader(
        session_factory=app.state.session_factory,
        history=history,
        logger=logger,
    )
    app.state.paper_trader = paper_trader

    alert_engine = AlertEngine(
        consumer,
        producer,
        settings.alerts_topic,
        app.state.session_factory,
        logger,
        history=history,
        liquidations=liquidations,
        imbalances=imbalances,
        large_prints=large_prints,
        paper_trader=paper_trader,
    )
    engine_task = asyncio.create_task(alert_engine.run())

    # Admin backfills run here so the HTTP request only queues the job. The
    # worker claims one job at a time and records progress in PostgreSQL.
    backfill_worker = BackfillWorker(
        session_factory=app.state.session_factory,
        history=history,
        settings=settings,
        logger=logger,
    )
    app.state.backfill_worker = backfill_worker
    backfill_task = asyncio.create_task(backfill_worker.run())

    # Rule backtests are queued by the API and replayed here, so a long range
    # never holds an HTTP request open.
    backtest_worker = BacktestWorker(
        session_factory=app.state.session_factory,
        settings=settings,
        logger=logger,
    )
    app.state.backtest_worker = backtest_worker
    backtest_task = asyncio.create_task(backtest_worker.run())

    # Walk-forward sweeps replay many parameter combinations, so they run on
    # their own worker and never hold an HTTP request open.
    optimization_worker = OptimizationWorker(
        session_factory=app.state.session_factory,
        settings=settings,
        logger=logger,
    )
    app.state.optimization_worker = optimization_worker
    optimization_task = asyncio.create_task(optimization_worker.run())

    # All provider calls happen here, never on the candle evaluation path.
    box = SecretBox(settings.notification_secret_key)
    if not box.enabled:
        logger.warning(
            "NOTIFICATION_SECRET_KEY is not set; tenant channel secrets cannot be stored"
        )
    notification_worker = NotificationWorker(
        session_factory=app.state.session_factory,
        settings=settings,
        logger=logger,
        dispatcher=dispatcher,
        box=box,
    )
    app.state.notification_worker = notification_worker
    notification_task = asyncio.create_task(notification_worker.run())

    # The derivatives poller stores funding/open-interest samples and feeds
    # funding rules through the same trigger path as candles. It is opt-in so
    # a bare stack (and the tests) make no outbound exchange calls.
    derivative_poller = DerivativePoller(
        session_factory=app.state.session_factory,
        engine=alert_engine,
        symbols=[
            item.strip()
            for item in settings.derivatives_symbols.split(",")
            if item.strip()
        ],
        logger=logger,
        base_url=settings.binance_futures_url,
        interval_seconds=settings.derivatives_poll_seconds,
    )
    app.state.derivative_poller = derivative_poller
    derivative_task = (
        asyncio.create_task(derivative_poller.run())
        if settings.derivatives_poll_enabled
        else None
    )

    # Daily market digests: a scheduled summary delivered through the same
    # channels and stored so the API can serve it afterwards.
    digest_query_client = httpx.AsyncClient(
        base_url=settings.query_service_url, timeout=10.0
    )
    market_digest_worker = MarketDigestWorker(
        session_factory=app.state.session_factory,
        query_client=digest_query_client,
        logger=logger,
        timezone=settings.market_digest_timezone,
        internal_token=settings.internal_auth_token,
        interval_seconds=settings.market_digest_poll_seconds,
        deliver=notification_worker.send_market_digest,
    )
    app.state.market_digest_worker = market_digest_worker
    market_digest_task = asyncio.create_task(market_digest_worker.run())

    logger.info("alert service started", port=settings.http_port)
    try:
        yield
    finally:
        engine_task.cancel()
        backfill_task.cancel()
        backtest_task.cancel()
        optimization_task.cancel()
        notification_task.cancel()
        market_digest_task.cancel()
        if derivative_task is not None:
            derivative_task.cancel()
        await asyncio.gather(
            backfill_task,
            backtest_task,
            optimization_task,
            notification_task,
            market_digest_task,
            *([derivative_task] if derivative_task is not None else []),
            return_exceptions=True,
        )
        await digest_query_client.aclose()
        await consumer.stop()
        await producer.stop()
        await engine.dispose()
        logger.info("alert service stopped")


def _build_dispatcher(settings: Settings) -> NotificationDispatcher:
    dispatcher = NotificationDispatcher()

    if settings.smtp_host and settings.smtp_from and settings.smtp_to:
        to_addrs = [a.strip() for a in settings.smtp_to.split(",") if a.strip()]
        dispatcher.add_channel(
            EmailChannel(
                smtp_host=settings.smtp_host,
                smtp_port=settings.smtp_port,
                username=settings.smtp_username,
                password=settings.smtp_password,
                from_addr=settings.smtp_from,
                to_addrs=to_addrs,
            )
        )

    if settings.slack_webhook_url:
        dispatcher.add_channel(SlackWebhookChannel(settings.slack_webhook_url))

    if settings.telegram_bot_token and settings.telegram_chat_id:
        dispatcher.add_channel(
            TelegramChannel(
                bot_token=settings.telegram_bot_token,
                chat_id=settings.telegram_chat_id,
            )
        )

    if settings.webhook_url:
        headers = {}
        if settings.webhook_auth_header:
            headers["Authorization"] = settings.webhook_auth_header
        dispatcher.add_channel(WebhookChannel(settings.webhook_url, headers))

    return dispatcher


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    app = FastAPI(title="cryptoscope alert service", lifespan=lifespan)
    app.state.settings = settings
    # Tenant headers are trusted, so only the gateway (which presents the
    # shared internal token) may reach the API routes.
    app.add_middleware(InternalAuthMiddleware, token=settings.internal_auth_token)
    app.include_router(router)

    FastAPIInstrumentor.instrument_app(app)
    return app


app = create_app()
