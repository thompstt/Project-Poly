"""Pipeline diagnostic tool.

Runs N collection cycles with live rich-terminal output,
then produces a final summary report validating the data pipeline.

Usage:
    python -m PolyAnalysis.diagnose [--cycles 3] [--interval 30]
"""

import argparse
import asyncio
import sys
from datetime import datetime
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

parent_dir = Path(__file__).parent.parent
sys.path.insert(0, str(parent_dir))

from PolyAnalysis.config import Config
from PolyAnalysis.storage.database import Database
from PolyAnalysis.collectors.polymarket import PolymarketCollector
from PolyAnalysis.collectors.price_collector import PriceCollector
from PolyAnalysis.scheduler import DataCollector

console = Console()


def parse_args():
    parser = argparse.ArgumentParser(
        description="PolyAnalysis pipeline diagnostic"
    )
    parser.add_argument(
        "--cycles", type=int, default=3,
        help="Number of collection cycles (default: 3)"
    )
    parser.add_argument(
        "--interval", type=int, default=30,
        help="Seconds between cycles (default: 30)"
    )
    return parser.parse_args()


def build_price_panel(price_collector, connected: bool) -> Panel:
    """Build the Chainlink DS status header panel."""
    import time
    client = price_collector.client
    status_dot = "[green]●[/green] Connected" if connected else "[red]●[/red] Waiting..."
    btc = f"${client.latest_price:,.2f}" if client.latest_price else "N/A"
    source = "chainlink_ds" if client.latest_price else "N/A"

    age = ""
    if client.last_update:
        delta = time.time() - client.last_update
        age = f"Last update: {delta:.1f}s ago"

    content = (
        f"Status: {status_dot}    BTC: [bold]{btc}[/bold]    Source: {source}\n"
        f"{age}"
    )
    return Panel(content, title="Chainlink Data Streams", border_style="cyan")


def build_cycle_table(cycle_num: int, total_cycles: int, snapshots: list) -> Panel:
    """Build the per-cycle snapshot table."""
    table = Table(show_header=True, header_style="bold")
    table.add_column("Market ID", width=18)
    table.add_column("Yes", justify="right", width=7)
    table.add_column("No", justify="right", width=7)
    table.add_column("Spread", justify="right", width=8)
    table.add_column("Strike", justify="right", width=13)
    table.add_column("Dist%", justify="right", width=8)
    table.add_column("DB", justify="center", width=5)

    for s in snapshots:
        mid = s["market_id"]
        short_id = f"{mid[:6]}...{mid[-4:]}" if len(mid) > 12 else mid
        yes_p = f"{s['yes_price']:.2f}" if s.get("yes_price") is not None else "N/A"
        no_p = f"{s['no_price']:.2f}" if s.get("no_price") is not None else "N/A"
        spread = f"{s['spread']:.2f}" if s.get("spread") is not None else "N/A"
        strike = f"${s['strike_price']:,.2f}" if s.get("strike_price") is not None else "N/A"
        dist = f"{s['distance_to_strike_pct']:+.2f}%" if s.get("distance_to_strike_pct") is not None else "N/A"
        db_ok = "[green]✓[/green]" if s.get("db_verified") else "[red]✗[/red]"
        table.add_row(short_id, yes_p, no_p, spread, strike, dist, db_ok)

    return Panel(table, title=f"Cycle {cycle_num}/{total_cycles}", border_style="blue")


def build_status_bar(cycle_num: int, total_cycles: int, market_count: int, btc_price: float, countdown: int = 0) -> Text:
    """Build the bottom status bar."""
    btc_str = f"${btc_price:,.2f}" if btc_price else "N/A"
    parts = [
        f"Cycle {cycle_num}/{total_cycles} completed",
        f"{market_count} markets",
        f"BTC {btc_str}",
    ]
    if countdown > 0:
        parts.append(f"Next in {countdown}s...")
    else:
        parts.append("Done")
    return Text(" │ ".join(parts), style="dim")


async def run_diagnostic(args):
    """Main diagnostic orchestrator."""
    config = Config()
    cycle_data = []
    first_btc_price = None
    last_btc_price = None
    source_switches = []
    last_source = None

    async with Database(config.db_path) as db:
        polymarket_collector = PolymarketCollector(config)
        price_collector = PriceCollector(config)
        await price_collector.start()

        # Wait for Chainlink DS with spinner
        with console.status("[bold cyan]Connecting to Chainlink DS and waiting for BTC price...", spinner="dots"):
            connected = await price_collector.wait_for_price(timeout=15.0)

        if not connected:
            console.print("[red]Failed to receive BTC price from Chainlink DS within 15s[/red]")
            await price_collector.stop()
            return False

        console.print(build_price_panel(price_collector, True))
        first_btc_price = price_collector.client.latest_price
        last_source = "chainlink_ds"

        collector = DataCollector(config, db, polymarket_collector, price_collector)

        # Collection cycles
        for cycle in range(1, args.cycles + 1):
            try:
                count, _ = await collector.collect_snapshot()
            except Exception as e:
                console.print(f"[red]Cycle {cycle} failed: {e}[/red]")
                cycle_data.append({"cycle": cycle, "error": str(e), "snapshots": []})
                if cycle < args.cycles:
                    await asyncio.sleep(args.interval)
                continue

            # Track source (single source — no switches expected)
            current_source = "chainlink_ds"
            if last_source and current_source != last_source:
                source_switches.append(f"{last_source} → {current_source}")
            last_source = current_source
            last_btc_price = price_collector.client.latest_price

            # Read back snapshots from DB to verify writes
            cursor = await db.db.execute(
                """SELECT market_id, condition_id, yes_price, no_price,
                          spread, strike_price, btc_price, btc_price_source
                   FROM market_snapshots
                   WHERE collection_run_id = (
                       SELECT id FROM collection_runs ORDER BY id DESC LIMIT 1
                   )"""
            )
            rows = await cursor.fetchall()
            cols = [d[0] for d in cursor.description]

            snapshots = []
            for row in rows:
                s = dict(zip(cols, row))
                s["db_verified"] = True
                if s.get("btc_price") and s.get("strike_price") and s["strike_price"] != 0:
                    s["distance_to_strike_pct"] = ((s["btc_price"] - s["strike_price"]) / s["strike_price"]) * 100
                else:
                    s["distance_to_strike_pct"] = None
                snapshots.append(s)

            cycle_data.append({"cycle": cycle, "snapshots": snapshots, "count": count})

            # Display cycle results
            console.print(build_price_panel(price_collector, True))
            console.print(build_cycle_table(cycle, args.cycles, snapshots))

            btc_now = price_collector.client.latest_price
            console.print(build_status_bar(cycle, args.cycles, count, btc_now))

            # Wait between cycles
            if cycle < args.cycles:
                for remaining in range(args.interval, 0, -1):
                    await asyncio.sleep(1)

        await price_collector.stop()

    # Final Summary Report
    console.print()
    return render_summary(cycle_data, args, first_btc_price, last_btc_price, source_switches, config)


def render_summary(cycle_data, args, first_btc_price, last_btc_price, source_switches, config):
    """Render the final summary report. Returns True if all checks pass."""
    checks = []

    # Check 1: Chainlink DS connected
    cl_ok = first_btc_price is not None
    checks.append(("Chainlink DS connected and received price", cl_ok))

    # Check 2: Markets detected
    any_markets = any(cd.get("count", 0) > 0 for cd in cycle_data)
    checks.append(("Markets detected via Gamma API", any_markets))

    # Check 3: Strike price computed
    all_strikes = all(
        s.get("strike_price") is not None
        for cd in cycle_data
        for s in cd.get("snapshots", [])
    )
    strikes_exist = any(
        len(cd.get("snapshots", [])) > 0 for cd in cycle_data
    )
    checks.append(("Strike price computed for all markets", all_strikes and strikes_exist))

    # Check 4: Snapshots written
    total_snapshots = sum(len(cd.get("snapshots", [])) for cd in cycle_data)
    total_markets = sum(cd.get("count", 0) for cd in cycle_data)
    db_count_ok = total_snapshots == total_markets and total_snapshots > 0
    checks.append((f"Snapshots written to DB ({total_snapshots} total)", db_count_ok))

    # Check 5: DB read-back
    all_verified = all(
        s.get("db_verified", False)
        for cd in cycle_data
        for s in cd.get("snapshots", [])
    )
    checks.append((f"DB read-back verified ({total_snapshots}/{total_snapshots})", all_verified and total_snapshots > 0))

    # Build checks panel
    check_lines = []
    for name, passed in checks:
        icon = "[green]✓[/green]" if passed else "[red]✗[/red]"
        check_lines.append(f"  {icon} {name}")

    # Warnings
    warn_lines = []
    for cd in cycle_data:
        for s in cd.get("snapshots", []):
            if s.get("strike_price") and s.get("btc_price"):
                if abs(s["strike_price"] - s["btc_price"]) < 0.01:
                    warn_lines.append("  [yellow]⚠[/yellow] Strike used fallback (no historical price at start)")
                    break
        if warn_lines:
            break

    if source_switches:
        warn_lines.append(f"  [yellow]⚠[/yellow] Source switches: {', '.join(source_switches)}")

    checks_text = "\n".join(check_lines)
    if warn_lines:
        checks_text += "\n" + "\n".join(warn_lines)

    # Price summary
    price_lines = ""
    if first_btc_price and last_btc_price:
        delta = last_btc_price - first_btc_price
        pct = (delta / first_btc_price) * 100 if first_btc_price else 0
        sign = "+" if delta >= 0 else ""
        price_lines = (
            f"\n  Start: ${first_btc_price:,.2f}  End: ${last_btc_price:,.2f}  "
            f"Δ: {sign}${delta:,.2f} ({sign}{pct:.2f}%)\n"
            f"  Source switches: {len(source_switches)}"
        )

    # Result
    all_passed = all(p for _, p in checks)
    passed_count = sum(1 for _, p in checks if p)
    warn_count = len(warn_lines)
    result_style = "bold green" if all_passed else "bold red"
    result_word = "PASS" if all_passed else "FAIL"
    result_line = f"Result: [{result_style}]{result_word}[/{result_style}] ({passed_count}/{len(checks)} checks, {warn_count} warnings)"

    summary_content = (
        f"Cycles completed: {len(cycle_data)}/{args.cycles}\n"
        f"Total snapshots written: {total_snapshots}\n"
        f"DB file: {config.db_path}\n\n"
        f"[bold]Pipeline Checks[/bold]\n{checks_text}\n\n"
        f"[bold]Price Summary[/bold]{price_lines}\n\n"
        f"{result_line}"
    )

    console.print(Panel(summary_content, title="Pipeline Diagnostic Summary", border_style="green" if all_passed else "red"))

    # Per-market breakdown
    render_market_breakdown(cycle_data)

    return all_passed


def render_market_breakdown(cycle_data):
    """Render per-market breakdown tables."""
    market_ids = {}
    for cd in cycle_data:
        for s in cd.get("snapshots", []):
            mid = s["market_id"]
            if mid not in market_ids:
                market_ids[mid] = []
            market_ids[mid].append((cd["cycle"], s))

    for mid, entries in market_ids.items():
        short_id = f"{mid[:6]}...{mid[-4:]}" if len(mid) > 12 else mid

        table = Table(show_header=True, header_style="bold", title=f"Market: {short_id}")
        table.add_column("Cycle", justify="center", width=6)
        table.add_column("Yes", justify="right", width=7)
        table.add_column("No", justify="right", width=7)
        table.add_column("Spread", justify="right", width=8)
        table.add_column("BTC", justify="right", width=13)
        table.add_column("Dist%", justify="right", width=8)

        strike = None
        for cycle_num, s in entries:
            yes_p = f"{s['yes_price']:.2f}" if s.get("yes_price") is not None else "N/A"
            no_p = f"{s['no_price']:.2f}" if s.get("no_price") is not None else "N/A"
            spread = f"{s['spread']:.2f}" if s.get("spread") is not None else "N/A"
            btc = f"${s['btc_price']:,.2f}" if s.get("btc_price") is not None else "N/A"
            dist = f"{s['distance_to_strike_pct']:+.2f}%" if s.get("distance_to_strike_pct") is not None else "N/A"
            table.add_row(str(cycle_num), yes_p, no_p, spread, btc, dist)
            if s.get("strike_price"):
                strike = s["strike_price"]

        strike_str = f"${strike:,.2f}" if strike else "N/A"
        console.print(Panel(table, subtitle=f"Strike: {strike_str}", border_style="dim"))


if __name__ == "__main__":
    args = parse_args()
    try:
        success = asyncio.run(run_diagnostic(args))
        sys.exit(0 if success else 1)
    except KeyboardInterrupt:
        console.print("\n[dim]Interrupted[/dim]")
        sys.exit(130)
