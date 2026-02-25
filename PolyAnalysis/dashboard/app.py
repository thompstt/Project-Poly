"""PolyAnalysis Dashboard — NiceGUI application."""
import asyncio
import logging
import socket
import sys
import time
from nicegui import ui, app

from PolyAnalysis.config import Config
from PolyAnalysis.dashboard.pipeline import PipelineManager
from PolyAnalysis.dashboard.state import DashboardState, poll_db, poll_db_for_engine
from PolyAnalysis.dashboard.alerts import AlertEngine
from PolyAnalysis.dashboard.panels import (
    btc_price, active_markets, spread,
    es_probability, indicator_distance, hist_volatility, vol_adjusted_distance,
    volume, price_source, collection_runs,
    alerts_feed, terminal_log,
    probability_decay, yes_ema, btc_momentum,
    up_under,
)
from PolyAnalysis.dashboard.panels import summary_card
from PolyAnalysis.dashboard.panels import paper_trader_card
from PolyAnalysis.dashboard.panels._indicator_extract import extract_indicators
from PolyAnalysis.paper_trader.engine import PaperTraderEngine

logger = logging.getLogger(__name__)

config = Config()
pipeline = PipelineManager(config)
state = DashboardState()
alert_engine = AlertEngine()
paper_engine = PaperTraderEngine(config)
_engine_state_5m = DashboardState()
_engine_state_15m = DashboardState()
_poll_task: asyncio.Task | None = None
_paper_task: asyncio.Task | None = None
_engine_tick_event: asyncio.Event | None = None
_engine_state_lock: asyncio.Lock | None = None


async def startup():
    # Dashboard UI is now available — suppress console output (everything
    # is visible in the dashboard terminal card). Keep CRITICAL so fatal
    # errors still print to stderr.
    for h in logging.getLogger().handlers:
        if isinstance(h, logging.StreamHandler) and not isinstance(
            h, terminal_log._DashboardLogHandler
        ):
            h.setLevel(logging.CRITICAL)

    logger.info("Starting pipeline...")
    try:
        await pipeline.start()
    except Exception as e:
        logger.error(f"Pipeline start failed (will continue with DB polling): {e}")

    await poll_db(state, config.db_path)
    logger.info(f"Initial poll: {len(state.snapshots)} snapshots, btc={state.btc_price}")

    try:
        await paper_engine.initialize(config.db_path)
    except Exception as e:
        logger.error(f"Paper trader init failed: {e}")

    global _engine_tick_event, _engine_state_lock
    _engine_tick_event = asyncio.Event()
    _engine_state_lock = asyncio.Lock()

    async def _poll_loop():
        last_engine_versions = (-1, -1)
        try:
            while True:
                await asyncio.sleep(1)
                try:
                    await poll_db(state, config.db_path)
                    # Engine polls are independent — run concurrently
                    assert _engine_state_lock is not None
                    async with _engine_state_lock:
                        await asyncio.gather(
                            poll_db_for_engine(_engine_state_15m, config.db_path, duration=900),
                            poll_db_for_engine(_engine_state_5m, config.db_path, duration=300),
                        )
                    engine_versions = (
                        _engine_state_15m.data_version,
                        _engine_state_5m.data_version,
                    )
                    if engine_versions != last_engine_versions:
                        last_engine_versions = engine_versions
                        if _engine_tick_event is not None:
                            _engine_tick_event.set()
                    spreads = [s.get("spread") for s in state.snapshots[:20] if s.get("spread") is not None]
                    liq_vals = [s.get("liquidity") for s in state.snapshots[:20] if s.get("liquidity") is not None]
                    # Collect recent market errors (last 2 min) for alert engine
                    from datetime import datetime, timezone
                    recent_errors = [
                        e for e in pipeline._recent_errors
                        if (datetime.now(timezone.utc) - e.get("timestamp", datetime.now(timezone.utc))).total_seconds() < 120
                    ] if pipeline._recent_errors else []
                    alert_engine.evaluate(
                        btc_timestamp=state.btc_timestamp,
                        collection_runs=state.collection_runs[:1],
                        active_market_count=len(state.active_markets),
                        spreads=spreads,
                        liquidity_values=liq_vals,
                        collector_active=pipeline.collector_active,
                        collector_snapshot_active=pipeline.snapshot_active,
                        market_errors=recent_errors,
                        engine_health=paper_engine.engine_health,
                    )
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    logger.error(f"Poll loop error: {e}")
        except asyncio.CancelledError:
            pass

    async def _paper_loop():
        try:
            while True:
                try:
                    if _engine_tick_event is not None:
                        await asyncio.wait_for(_engine_tick_event.wait(), timeout=1.0)
                        _engine_tick_event.clear()
                    else:
                        await asyncio.sleep(1)

                    # Paper trader — both durations every tick.
                    # Resolution check on first call only (it's duration-agnostic).
                    assert _engine_state_lock is not None
                    async with _engine_state_lock:
                        await paper_engine.process_tick(_engine_state_15m)
                        await paper_engine.process_tick(
                            _engine_state_5m, skip_resolution_check=True,
                        )
                except asyncio.TimeoutError:
                    # Keep resolution checks progressing even if no new snapshots.
                    assert _engine_state_lock is not None
                    async with _engine_state_lock:
                        await paper_engine.process_tick(_engine_state_15m)
                        await paper_engine.process_tick(
                            _engine_state_5m, skip_resolution_check=True,
                        )
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    logger.error(f"Paper trader tick error: {e}")
                    paper_engine.record_error(str(e))
        except asyncio.CancelledError:
            pass

    global _poll_task, _paper_task
    _poll_task = asyncio.create_task(_poll_loop())
    _paper_task = asyncio.create_task(_paper_loop())


async def shutdown():
    # Stop background loops first so they don't use DB connections during cleanup.
    global _poll_task, _paper_task, _engine_tick_event, _engine_state_lock
    if _poll_task and not _poll_task.done():
        _poll_task.cancel()
        try:
            await asyncio.wait_for(_poll_task, timeout=2.0)
        except (asyncio.CancelledError, asyncio.TimeoutError):
            pass
    _poll_task = None
    if _paper_task and not _paper_task.done():
        _paper_task.cancel()
        try:
            await asyncio.wait_for(_paper_task, timeout=2.0)
        except (asyncio.CancelledError, asyncio.TimeoutError):
            pass
    _paper_task = None
    _engine_tick_event = None
    _engine_state_lock = None

    # Shut down paper trader
    try:
        await asyncio.wait_for(paper_engine.shutdown(), timeout=3.0)
    except asyncio.TimeoutError:
        logger.warning("Paper trader shutdown timed out")
    except Exception as e:
        logger.error(f"Paper trader shutdown error: {e}")

    logger.info("Stopping pipeline...")
    try:
        await asyncio.wait_for(pipeline.stop(), timeout=5.0)
    except asyncio.TimeoutError:
        logger.warning("Pipeline stop timed out — forcing cleanup")
    # Close all persistent poll connections
    from PolyAnalysis.dashboard.state import _poll_connections
    for conn in _poll_connections.values():
        try:
            await conn.close()
        except Exception:
            pass
    _poll_connections.clear()
    # Ensure lockfile removed even if pipeline.stop() was incomplete
    if pipeline.lockfile_path.exists():
        pipeline.lockfile_path.unlink(missing_ok=True)


app.on_startup(startup)
app.on_shutdown(shutdown)


def _status_color() -> str:
    if alert_engine.active_alerts:
        from PolyAnalysis.dashboard.alerts import Severity
        if any(a.severity == Severity.CRITICAL for a in alert_engine.active_alerts):
            return "text-red-500"
        return "text-yellow-500"
    return "text-green-500"



@ui.page("/")
def index():
    ui.dark_mode(True)
    ui.colors(primary="#3b82f6")
    ui.add_head_html("<style>.modebar{display:none !important;}</style>")
    TAB_SUMMARY = "summary"
    TAB_DETAIL = "detail"
    TAB_DEBUG = "debug"
    updaters_by_tab: dict[str, list] = {
        TAB_SUMMARY: [],
        TAB_DETAIL: [],
        TAB_DEBUG: [],
    }
    live_updaters_by_tab: dict[str, list] = {
        TAB_SUMMARY: [],
        TAB_DETAIL: [],
        TAB_DEBUG: [],
    }
    active_tab = [TAB_SUMMARY]
    _force_tab_refresh = [False]
    _refresh_now = [lambda: None]

    def register(updater, *, tab: str, live: bool = False):
        updaters_by_tab.setdefault(tab, []).append(updater)
        if live:
            live_updaters_by_tab.setdefault(tab, []).append(updater)

    # Status bar labels
    with ui.header().classes("items-center justify-between px-6").style("background-color: #1a1a1a"):
        ui.label("PolyAnalysis").classes("text-xl font-bold text-gray-200")

        with ui.row().classes("items-center gap-6"):
            # Duration toggle: 5M / 15M
            _active_cls = "text-xs font-bold px-2 py-0.5 rounded cursor-pointer bg-blue-900 text-blue-300"
            _inactive_cls = "text-xs font-bold px-2 py-0.5 rounded cursor-pointer bg-gray-800 text-gray-500 hover:text-gray-300"
            with ui.row().classes("items-center gap-1"):
                btn_5m = ui.label("5M").classes(
                    _active_cls if state.selected_duration == 300 else _inactive_cls
                )
                btn_15m = ui.label("15M").classes(
                    _active_cls if state.selected_duration == 900 else _inactive_cls
                )

                def _select_duration(dur: int):
                    state.selected_duration = dur
                    # Force full snapshot reload on next poll
                    state._snapshot_context = ()
                    state.snapshots = []
                    state.data_version += 1
                    btn_5m.classes(replace=_active_cls if dur == 300 else _inactive_cls)
                    btn_15m.classes(replace=_active_cls if dur == 900 else _inactive_cls)

                btn_5m.on("click", lambda: _select_duration(300))
                btn_15m.on("click", lambda: _select_duration(900))

            # Current market title
            market_label = ui.label(state.current_market_title or "").classes(
                "text-xs text-gray-400"
            ).style("max-width: 350px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;")

            # Pipeline health badge
            health_badge = ui.label("● Healthy").classes("text-xs text-green-400 font-semibold")
            # Engine health badge
            engine_badge = ui.label("○ Engine Off").classes("text-xs text-gray-500 font-semibold")

    # Tabbed layout
    with ui.element("div").classes("p-6 max-w-screen-2xl mx-auto"):
        with ui.tabs().classes("w-full") as tabs:
            tab_summary = ui.tab("Summary")
            tab_detail = ui.tab("Detail")
            tab_debug = ui.tab("Debug")

        tab_key_by_value = {
            tab_summary: TAB_SUMMARY,
            tab_detail: TAB_DETAIL,
            tab_debug: TAB_DEBUG,
        }

        def _tab_key(value) -> str:
            if value in tab_key_by_value:
                return tab_key_by_value[value]
            if isinstance(value, str):
                text = value.strip().lower()
                if text.startswith("sum"):
                    return TAB_SUMMARY
                if text.startswith("det"):
                    return TAB_DETAIL
                if text.startswith("deb"):
                    return TAB_DEBUG
            return active_tab[0]

        def _on_tab_change(e):
            key = _tab_key(e.value)
            if key == active_tab[0]:
                return
            active_tab[0] = key
            _force_tab_refresh[0] = True
            _refresh_now[0]()

        tabs.on_value_change(_on_tab_change)

        with ui.tab_panels(tabs, value=tab_summary).classes("w-full"):
            # ── Summary tab — lightweight, both durations ──
            with ui.tab_panel(tab_summary):
                register(paper_trader_card.render_panel(
                    state, paper_engine, market_duration=900, show_toggle=True,
                ), tab=TAB_SUMMARY)
                ui.element("div").classes("h-3")
                register(paper_trader_card.render_panel(
                    state, paper_engine, market_duration=300, show_toggle=False,
                ), tab=TAB_SUMMARY)

            # ── Detail tab — full view for selected duration ──
            with ui.tab_panel(tab_detail):
                register(summary_card.render_panel(state), tab=TAB_DETAIL)
                register(
                    paper_trader_card.render_panel(state, paper_engine, show_toggle=False),
                    tab=TAB_DETAIL,
                )
                ui.element("div").classes("h-3")

                with ui.grid(columns=4).classes("w-full gap-4"):
                    # Row 1: Core market data
                    register(btc_price.render_panel(state), tab=TAB_DETAIL, live=True)
                    register(up_under.render_panel(state), tab=TAB_DETAIL)
                    register(spread.render_panel(state), tab=TAB_DETAIL)
                    register(volume.render_panel(state), tab=TAB_DETAIL)

                    # Row 2: Indicators
                    register(es_probability.render_panel(state), tab=TAB_DETAIL)
                    register(indicator_distance.render_panel(state), tab=TAB_DETAIL)
                    register(hist_volatility.render_panel(state), tab=TAB_DETAIL)
                    register(vol_adjusted_distance.render_panel(state), tab=TAB_DETAIL)

                    # Row 3: Time & momentum
                    register(probability_decay.render_panel(state), tab=TAB_DETAIL)
                    register(yes_ema.render_panel(state), tab=TAB_DETAIL)
                    register(btc_momentum.render_panel(state), tab=TAB_DETAIL)

            # ── Debug tab ──
            with ui.tab_panel(tab_debug):
                with ui.grid(columns=4).classes("w-full gap-4"):
                    register(active_markets.render_panel(state), tab=TAB_DEBUG)
                    register(price_source.render_panel(state), tab=TAB_DEBUG, live=True)
                    register(
                        alerts_feed.render_panel(state, alert_engine, pipeline),
                        tab=TAB_DEBUG,
                        live=True,
                    )
                    register(collection_runs.render_panel(state), tab=TAB_DEBUG)

                # Terminal log — full width, below debug tools
                register(terminal_log.render_panel(), tab=TAB_DEBUG, live=True)

    _prev_health = ["healthy"]
    _prev_engine_health = ["stopped"]
    _last_render_version = [-1]
    _last_slow_log = [0.0]

    def _call_updaters(callbacks):
        timings: list[tuple[str, float]] = []
        for updater in callbacks:
            started = time.perf_counter()
            try:
                updater()
            except Exception:
                logger.exception("Dashboard updater failed: %r", updater)
            finally:
                timings.append(
                    (
                        getattr(updater, "__qualname__", getattr(updater, "__name__", repr(updater))),
                        (time.perf_counter() - started) * 1000.0,
                    )
                )
        return timings

    def refresh_all():
        started = time.perf_counter()
        updater_timings: list[tuple[str, float]] = []
        try:
            # Read live BTC price from Chainlink DS client (sub-second), bypassing DB
            _pc = pipeline._price_collector
            if _pc and _pc.client.latest_price is not None:
                from datetime import datetime, timezone
                state.update_btc(_pc.client.latest_price, "chainlink_ds", datetime.now(timezone.utc))

            # Pipeline health badge
            health = pipeline.pipeline_health
            if health == "healthy":
                health_badge.text = "● Healthy"
                health_badge.classes(replace="text-xs text-green-400 font-semibold")
                health_badge.tooltip("")
            elif health == "degraded":
                health_badge.text = "▲ Degraded"
                health_badge.classes(replace="text-xs text-yellow-400 font-semibold")
                health_badge.tooltip(pipeline._last_error or "")
            elif health == "error":
                health_badge.text = "✖ Error"
                health_badge.classes(replace="text-xs text-red-500 font-semibold")
                health_badge.tooltip(pipeline._last_error or "")
            else:
                health_badge.text = "○ Stopped"
                health_badge.classes(replace="text-xs text-gray-500 font-semibold")
                health_badge.tooltip("")
            # Toast on health transitions
            if health != _prev_health[0]:
                if health == "degraded":
                    ui.notify(
                        f"Collection degraded: {pipeline._last_error}",
                        type="warning", position="top-right", close_button=True,
                    )
                elif health == "error":
                    ui.notify(
                        f"Collection errors: {pipeline._last_error}",
                        type="negative", position="top-right", close_button=True,
                    )
                elif health == "healthy" and _prev_health[0] in ("degraded", "error"):
                    ui.notify(
                        "Collection recovered",
                        type="positive", position="top-right", close_button=True,
                    )
                _prev_health[0] = health

            # Engine health badge
            eng_health = paper_engine.engine_health
            if eng_health == "healthy":
                engine_badge.text = "● Engine OK"
                engine_badge.classes(replace="text-xs text-green-400 font-semibold")
                engine_badge.tooltip("")
            elif eng_health == "stale":
                engine_badge.text = "▲ Engine Stale"
                engine_badge.classes(replace="text-xs text-yellow-400 font-semibold")
                engine_badge.tooltip("No decision tick in >30s")
            elif eng_health == "error":
                engine_badge.text = "✖ Engine Error"
                engine_badge.classes(replace="text-xs text-red-500 font-semibold")
                engine_badge.tooltip(paper_engine._last_error or "")
            else:
                engine_badge.text = "○ Engine Off"
                engine_badge.classes(replace="text-xs text-gray-500 font-semibold")
                engine_badge.tooltip("")
            if eng_health != _prev_engine_health[0]:
                if eng_health == "stale":
                    ui.notify(
                        "Paper trader engine stale — no decisions in >30s",
                        type="warning", position="top-right", close_button=True,
                    )
                elif eng_health == "error":
                    ui.notify(
                        f"Paper trader engine error: {paper_engine._last_error}",
                        type="negative", position="top-right", close_button=True,
                    )
                elif eng_health == "healthy" and _prev_engine_health[0] in ("stale", "error"):
                    ui.notify(
                        "Paper trader engine recovered",
                        type="positive", position="top-right", close_button=True,
                    )
                _prev_engine_health[0] = eng_health

            # Market indicator
            market_label.text = state.current_market_title or ""

            tab = active_tab[0]
            if _force_tab_refresh[0] or state.data_version != _last_render_version[0]:
                # Warm shared indicator cache once per data_version for detail panels.
                if tab == TAB_DETAIL:
                    extract_indicators(state)
                _last_render_version[0] = state.data_version
                updater_timings = _call_updaters(updaters_by_tab.get(tab, []))
                _force_tab_refresh[0] = False
            else:
                updater_timings = _call_updaters(live_updaters_by_tab.get(tab, []))
        except Exception:
            logger.exception("Dashboard refresh tick failed")
        finally:
            duration_ms = (time.perf_counter() - started) * 1000.0
            now_monotonic = time.monotonic()
            if duration_ms >= 250 and (now_monotonic - _last_slow_log[0]) >= 30:
                top = sorted(
                    [t for t in updater_timings if t[1] >= 2.0],
                    key=lambda x: x[1],
                    reverse=True,
                )[:5]
                if top:
                    logger.warning(
                        "Slow dashboard refresh tick: %.1fms (top updaters: %s)",
                        duration_ms,
                        ", ".join(f"{name}={ms:.1f}ms" for name, ms in top),
                    )
                else:
                    logger.warning("Slow dashboard refresh tick: %.1fms", duration_ms)
                _last_slow_log[0] = now_monotonic

    _refresh_now[0] = refresh_all
    ui.timer(1.0, refresh_all)


def _port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def run():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    terminal_log.install_log_handler()

    port = 8080
    if _port_in_use(port):
        logger.error(f"Port {port} is already in use. Is another dashboard running?")
        sys.exit(1)

    ui.run(title="PolyAnalysis Dashboard", port=port, dark=True, reload=False)
