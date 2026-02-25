"""Tests for EV-Kelly DecisionRecord fields."""

from PolyAnalysis.paper_trader.models import DecisionRecord


def test_ev_kelly_fields_exist():
    """DecisionRecord has EV-Kelly fields with defaults."""
    rec = DecisionRecord()
    assert hasattr(rec, "p_model")
    assert hasattr(rec, "p_adjusted")
    assert hasattr(rec, "p_blended")
    assert hasattr(rec, "blend_alpha")
    assert hasattr(rec, "momentum_logit")
    assert hasattr(rec, "t_eff_seconds")
    assert hasattr(rec, "kelly_yes")
    assert hasattr(rec, "kelly_no")
    assert hasattr(rec, "hypothetical_action")
    assert hasattr(rec, "hypothetical_tier")
    assert rec.p_model == 0.0
    assert rec.kelly_yes == 0.0
    assert rec.hypothetical_action == ""
    assert rec.hypothetical_tier == ""
