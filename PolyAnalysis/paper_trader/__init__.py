"""Paper trader — autonomous trading simulation."""

from .engine import PaperTraderEngine
from .decision_pipeline import DecisionPipeline, PipelineOutput
from .position_manager import PositionManager, PositionSizing
from .market_resolver import MarketResolver
from .models import (
    DecisionRecord,
    FinalAction,
    HysteresisTransition,
    PaperAccount,
    PaperPosition,
    PositionStatus,
    TradeOutcome,
    VetoReason,
)
from .storage import PaperTraderStorage

__all__ = [
    "PaperTraderEngine",
    "DecisionPipeline",
    "PipelineOutput",
    "PositionManager",
    "PositionSizing",
    "MarketResolver",
    "PaperTraderStorage",
    "DecisionRecord",
    "FinalAction",
    "HysteresisTransition",
    "PaperAccount",
    "PaperPosition",
    "PositionStatus",
    "TradeOutcome",
    "VetoReason",
]
