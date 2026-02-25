from PolyAnalysis.dashboard.components.charts import (
    line_chart,
    sparkline,
    update_sparkline_figure,
)


def test_sparkline_strike_and_hovertemplate():
    fig = sparkline(
        ["2026-01-01 00:00:00", "2026-01-01 00:00:01"],
        [66000.0, 66039.0],
        strike=66020.0,
        hover_times=["00:00:00", "00:00:01"],
        y_hover_template="$%{y:,.0f}",
    )

    assert len(fig.layout.shapes) == 1
    assert fig.layout.shapes[0]["y0"] == 66020.0
    assert fig.data[0].hovertemplate == "%{customdata}<br>$%{y:,.0f}<extra></extra>"


def test_sparkline_default_hovertemplate_uses_value_only():
    fig = sparkline(["2026-01-01 00:00:00", "2026-01-01 00:00:01"], [1.0, 2.0])
    assert fig.data[0].hovertemplate == "%{customdata}<br>%{y}<extra></extra>"


def test_sparkline_update_can_remove_strike():
    fig = sparkline(["a", "b"], [1.0, 2.0], strike=1.5)
    assert len(fig.layout.shapes) == 1

    update_sparkline_figure(fig, ["a", "b"], [1.0, 2.0], strike=None)
    assert len(fig.layout.shapes) == 0


def test_line_chart_strike_line_added():
    fig = line_chart(["a", "b"], [1.0, 2.0], strike=1.2)
    assert len(fig.layout.shapes) == 1
    assert fig.layout.shapes[0]["y0"] == 1.2
