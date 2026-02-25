"""CSV export utilities."""

import logging
from datetime import datetime
from pathlib import Path
from typing import Optional

import pandas as pd

from api.models import ClosedPosition, LeaderboardEntry, Position

logger = logging.getLogger(__name__)


def _generate_filename(prefix: str, suffix: str = "") -> str:
    """Generate a timestamped filename.

    Args:
        prefix: Filename prefix
        suffix: Optional additional suffix

    Returns:
        Formatted filename with timestamp
    """
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    if suffix:
        return f"{prefix}_{suffix}_{timestamp}.csv"
    return f"{prefix}_{timestamp}.csv"


def export_leaderboard_csv(
    entries: list[LeaderboardEntry],
    category: str,
    time_period: str,
    output_dir: Optional[Path] = None,
    filename: Optional[str] = None,
) -> Path:
    """Export leaderboard data to CSV.

    Args:
        entries: List of LeaderboardEntry objects
        category: Category used for the query
        time_period: Time period used for the query
        output_dir: Directory to save the file (default: current directory)
        filename: Custom filename (default: auto-generated)

    Returns:
        Path to the exported file
    """
    if output_dir is None:
        output_dir = Path.cwd()
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    if filename is None:
        filename = _generate_filename(
            "PolyScraper_leaderboard",
            f"{category}_{time_period}".lower()
        )

    filepath = output_dir / filename

    data = []
    for entry in entries:
        data.append({
            "Rank": entry.rank,
            "Username": entry.username,
            "Proxy Wallet": entry.proxy_wallet,
            "PNL": entry.pnl,
            "Volume": entry.volume,
            "Trade Count": entry.trade_count if entry.trade_count is not None else "",
            "Win Ratio %": f"{entry.win_ratio:.1f}" if entry.win_ratio is not None else "",
            "Verified": entry.verified_badge,
            "X Username": entry.x_username or "",
        })

    df = pd.DataFrame(data)
    df.to_csv(filepath, index=False)

    logger.info(f"Exported {len(entries)} entries to {filepath}")
    return filepath


def export_positions_csv(
    positions: list[Position],
    username: str,
    output_dir: Optional[Path] = None,
    filename: Optional[str] = None,
) -> Path:
    """Export user positions to CSV.

    Args:
        positions: List of Position objects
        username: Username for the filename
        output_dir: Directory to save the file (default: current directory)
        filename: Custom filename (default: auto-generated)

    Returns:
        Path to the exported file
    """
    if output_dir is None:
        output_dir = Path.cwd()
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    safe_username = "".join(c if c.isalnum() else "_" for c in username)

    if filename is None:
        filename = _generate_filename(
            f"PolyScraper_{safe_username}_positions"
        )

    filepath = output_dir / filename

    data = []
    for pos in positions:
        data.append({
            "Market": pos.title or pos.condition_id,
            "Outcome": pos.outcome or f"Index {pos.outcome_index}",
            "Size": pos.size,
            "Avg Price": pos.avg_price,
            "Cur Price": pos.cur_price,
            "Initial Value": pos.initial_value,
            "Value": pos.current_value,
            "Cash PNL": pos.cash_pnl,
            "% PNL": pos.roi_percentage,
            "Slug": pos.market_slug or "",
            "Redeemable": pos.redeemable,
            "Resolved": pos.resolved,
            "Condition ID": pos.condition_id,
        })

    df = pd.DataFrame(data)
    df.to_csv(filepath, index=False)

    logger.info(f"Exported {len(positions)} positions to {filepath}")
    return filepath


def export_closed_positions_csv(
    positions: list[ClosedPosition],
    username: str,
    output_dir: Optional[Path] = None,
    filename: Optional[str] = None,
) -> Path:
    """Export closed positions to CSV.

    Args:
        positions: List of ClosedPosition objects
        username: Username for the filename
        output_dir: Directory to save the file (default: current directory)
        filename: Custom filename (default: auto-generated)

    Returns:
        Path to the exported file
    """
    if output_dir is None:
        output_dir = Path.cwd()
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    safe_username = "".join(c if c.isalnum() else "_" for c in username)

    if filename is None:
        filename = _generate_filename(
            f"PolyScraper_{safe_username}_closed_positions"
        )

    filepath = output_dir / filename

    data = []
    for pos in positions:
        total_bet = pos.total_bought * pos.avg_price
        payout = pos.realized_pnl + total_bet
        data.append({
            "Market": pos.title or pos.condition_id,
            "Outcome": pos.outcome or f"Index {pos.outcome_index}",
            "Size": pos.total_bought,
            "Avg Price": pos.avg_price,
            "Total Bet": total_bet,
            "Payout": payout,
            "Cash PNL": pos.realized_pnl,
            "% PNL": pos.percent_pnl * 100,
            "End Date": pos.end_date or "",
            "Slug": pos.slug or "",
            "Condition ID": pos.condition_id,
        })

    df = pd.DataFrame(data)
    df.to_csv(filepath, index=False)

    logger.info(f"Exported {len(positions)} closed positions to {filepath}")
    return filepath
