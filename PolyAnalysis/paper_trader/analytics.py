"""Query helpers for paper trading performance analysis."""

from typing import Any, Dict, List

from PolyAnalysis.indicators.ev_kelly import taker_fee_per_share
from PolyAnalysis.storage.database import Database


async def veto_accuracy(db: Database) -> Dict[str, Any]:
    """Analyze veto correctness after market resolution."""
    cursor = await db.db.execute(
        """SELECT
            vetoed_by,
            COUNT(*) as veto_count,
            SUM(CASE WHEN veto_was_correct THEN 1 ELSE 0 END) as correct_vetoes,
            AVG(CASE WHEN veto_was_correct THEN 1.0 ELSE 0.0 END) as veto_accuracy,
            SUM(CASE
                WHEN raw_action = 'BUY YES' THEN hypothetical_yes_pnl
                WHEN raw_action = 'BUY NO' THEN hypothetical_no_pnl
                ELSE 0
            END) as avoided_pnl
        FROM paper_decisions
        WHERE vetoed_by IS NOT NULL
          AND market_resolved_to IS NOT NULL
        GROUP BY vetoed_by"""
    )
    rows = await cursor.fetchall()
    cols = [d[0] for d in cursor.description]
    return [dict(zip(cols, row)) for row in rows]


async def stage_veto_rates(db: Database) -> List[Dict[str, Any]]:
    """Count how often each stage vetoes."""
    cursor = await db.db.execute(
        """SELECT
            vetoed_by,
            COUNT(*) as count,
            ROUND(COUNT(*) * 100.0 / (SELECT COUNT(*) FROM paper_decisions), 1) as pct
        FROM paper_decisions
        WHERE vetoed_by IS NOT NULL
        GROUP BY vetoed_by
        ORDER BY count DESC"""
    )
    rows = await cursor.fetchall()
    cols = [d[0] for d in cursor.description]
    return [dict(zip(cols, row)) for row in rows]


async def readiness_tier_accuracy(db: Database) -> List[Dict[str, Any]]:
    """Win rate and avg P&L by readiness tier."""
    cursor = await db.db.execute(
        """SELECT
            d.readiness_tier,
            COUNT(*) as trades,
            AVG(CASE WHEN p.outcome = 'WIN' THEN 1.0 ELSE 0.0 END) as win_rate,
            AVG(p.pnl) as avg_pnl
        FROM paper_decisions d
        JOIN paper_positions p ON d.position_id = p.position_id
        GROUP BY d.readiness_tier"""
    )
    rows = await cursor.fetchall()
    cols = [d[0] for d in cursor.description]
    return [dict(zip(cols, row)) for row in rows]


async def entropy_band_analysis(db: Database) -> List[Dict[str, Any]]:
    """Analyze outcomes by entropy bands."""
    cursor = await db.db.execute(
        """SELECT
            CASE
                WHEN normalized_entropy < 0.5 THEN 'low'
                WHEN normalized_entropy < 0.7 THEN 'medium'
                ELSE 'high'
            END as entropy_band,
            COUNT(*) as decisions,
            SUM(CASE WHEN entropy_passed THEN 1 ELSE 0 END) as passed,
            AVG(CASE WHEN position_id IS NOT NULL THEN
                (SELECT pnl FROM paper_positions WHERE position_id = d.position_id)
            END) as avg_pnl_when_traded
        FROM paper_decisions d
        GROUP BY entropy_band"""
    )
    rows = await cursor.fetchall()
    cols = [d[0] for d in cursor.description]
    return [dict(zip(cols, row)) for row in rows]


async def hysteresis_effectiveness(db: Database) -> List[Dict[str, Any]]:
    """Win rate by hysteresis transition type."""
    cursor = await db.db.execute(
        """SELECT
            d.hysteresis_transition,
            COUNT(*) as occurrences,
            AVG(CASE WHEN p.outcome = 'WIN' THEN 1.0 ELSE 0.0 END) as win_rate
        FROM paper_decisions d
        LEFT JOIN paper_positions p ON d.position_id = p.position_id
        WHERE d.final_action LIKE 'ENTER%'
        GROUP BY d.hysteresis_transition"""
    )
    rows = await cursor.fetchall()
    cols = [d[0] for d in cursor.description]
    return [dict(zip(cols, row)) for row in rows]


async def compute_fee_impact(db: Database) -> Dict[str, Any]:
    """Retroactive fee impact analysis on all closed positions.

    Applies Polymarket's dynamic taker fee formula to each trade
    and computes gross vs net PnL.
    """
    cursor = await db.db.execute(
        """SELECT position_id, market_id, entry_direction, entry_price,
                  entry_amount, shares_held, exit_price, exit_reason,
                  pnl, outcome
           FROM paper_positions
           WHERE status = 'CLOSED'
           ORDER BY entry_timestamp"""
    )
    rows = await cursor.fetchall()
    cols = [d[0] for d in cursor.description]

    trades: List[Dict[str, Any]] = []
    total_gross = 0.0
    total_entry_fees = 0.0
    total_exit_fees = 0.0

    for row in rows:
        r = dict(zip(cols, row))
        entry_p = r["entry_price"]
        shares = r["shares_held"]
        gross_pnl = r["pnl"] or 0.0
        exit_reason = r["exit_reason"] or ""

        ef = taker_fee_per_share(entry_p) * shares
        xf = 0.0 if exit_reason == "RESOLUTION" else taker_fee_per_share(r["exit_price"] or entry_p) * shares
        net_pnl = gross_pnl - ef - xf

        total_gross += gross_pnl
        total_entry_fees += ef
        total_exit_fees += xf

        trades.append({
            "position_id": r["position_id"],
            "market_id": r["market_id"],
            "direction": r["entry_direction"],
            "entry_price": entry_p,
            "shares": shares,
            "gross_pnl": gross_pnl,
            "entry_fee": ef,
            "exit_fee": xf,
            "net_pnl": net_pnl,
            "exit_reason": exit_reason,
            "outcome": r["outcome"],
        })

    total_fees = total_entry_fees + total_exit_fees
    total_net = total_gross - total_fees
    wins_gross = sum(1 for t in trades if t["gross_pnl"] > 0)
    wins_net = sum(1 for t in trades if t["net_pnl"] > 0)
    resolution_count = sum(1 for t in trades if t["exit_reason"] == "RESOLUTION")

    return {
        "trades": trades,
        "total_gross_pnl": total_gross,
        "total_entry_fees": total_entry_fees,
        "total_exit_fees": total_exit_fees,
        "total_fees": total_fees,
        "total_net_pnl": total_net,
        "trade_count": len(trades),
        "wins_gross": wins_gross,
        "wins_net": wins_net,
        "win_rate_gross": wins_gross / max(len(trades), 1),
        "win_rate_net": wins_net / max(len(trades), 1),
        "fees_pct_of_gross": (total_fees / abs(total_gross) * 100) if total_gross else 0,
        "resolution_count": resolution_count,
        "post_fee_profitable": total_net > 0,
    }


async def compute_base_rate_comparison(db: Database) -> Dict[str, Any]:
    """Compute YES/NO base rate from market_outcomes for comparison with model WR."""
    cursor = await db.db.execute(
        """SELECT
            COUNT(*) as total,
            SUM(CASE WHEN resolved_to = 'YES' THEN 1 ELSE 0 END) as yes_count,
            SUM(CASE WHEN resolved_to = 'NO' THEN 1 ELSE 0 END) as no_count,
            SUM(CASE WHEN was_traded = 1 THEN 1 ELSE 0 END) as traded,
            SUM(CASE WHEN was_traded = 0 THEN 1 ELSE 0 END) as untouched,
            SUM(CASE WHEN was_traded = 1 AND resolved_to = 'YES' THEN 1 ELSE 0 END) as traded_yes,
            SUM(CASE WHEN was_traded = 1 AND resolved_to = 'NO' THEN 1 ELSE 0 END) as traded_no,
            SUM(CASE WHEN resolution_source = 'chainlink_fallback' THEN 1 ELSE 0 END) as fallback_count,
            SUM(CASE WHEN chainlink_would_resolve != resolved_to THEN 1 ELSE 0 END) as mismatch_count
        FROM market_outcomes
        WHERE resolved_to IS NOT NULL"""
    )
    row = await cursor.fetchone()
    total = row[0] or 0
    yes_count = row[1] or 0
    no_count = row[2] or 0
    traded = row[3] or 0
    untouched = row[4] or 0
    traded_yes = row[5] or 0
    traded_no = row[6] or 0
    fallback_count = row[7] or 0
    mismatch_count = row[8] or 0

    return {
        "total_markets": total,
        "yes_count": yes_count,
        "no_count": no_count,
        "yes_base_rate": yes_count / max(total, 1),
        "no_base_rate": no_count / max(total, 1),
        "traded_count": traded,
        "untouched_count": untouched,
        "traded_yes": traded_yes,
        "traded_no": traded_no,
        "fallback_count": fallback_count,
        "mismatch_count": mismatch_count,
        "mismatch_rate": mismatch_count / max(total, 1),
    }
