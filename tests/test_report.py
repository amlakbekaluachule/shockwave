"""Scenario report export: a saved scenario round-trips into a
Markdown report carrying the run's key figures."""
import pytest

from shockwave.advanced import _totals
from shockwave.engine import Params, Shock
from shockwave.persistence import (Scenario, load_scenario, run_scenario,
                                   save_scenario)
from shockwave.report import (_usd, base_case_scenario, scenario_report,
                              write_report)

from test_base_case import CALIBRATED, base_case


def test_usd_formatting():
    assert _usd(-3025884085.97) == "-$3.026B"
    assert _usd(-1196622373.93) == "-$1.197B"
    assert _usd(-1766986452.00) == "-$1.767B"
    assert _usd(-883_000_000) == "-$883.0M"
    assert _usd(0) == "$0"
    assert _usd(42_500) == "$42,500"


def test_base_case_report_carries_the_locked_figures():
    b, _, _ = base_case()
    text = scenario_report(b["net"], b["fins"], base_case_scenario())
    assert "# Scenario report: Base case: Apple orders -20%" in text
    assert "| Supplier revenue | -$3.026B |" in text
    assert "| Supplier operating profit | -$1.197B |" in text
    assert "| Suppliers hit (loss over $50K) | 5 |" in text
    # Qualcomm leads the top-impacts table at its locked figure.
    assert "| QCOM | -$1.767B |" in text
    assert "## Method notes" in text
    assert "not forecasts" in text


def test_saved_scenario_round_trips_into_a_report(tmp_path):
    b, _, _ = base_case()
    scenario = Scenario("Apple orders -30%", [Shock("AAPL", -0.30)],
                        CALIBRATED, horizon=4, asof="2026-12-26")
    path = save_scenario(scenario, tmp_path / "apple30.json")
    loaded = load_scenario(path)
    assert loaded == scenario

    text = scenario_report(b["net"], b["fins"], loaded,
                           base=base_case_scenario())
    result = run_scenario(b["net"], b["fins"], loaded)
    totals = _totals(result, {"AAPL"})
    # The report's headline is the direct run's, formatted.
    assert f"| Supplier revenue | {_usd(totals['revenue_change'])} |" in text
    assert "| AAPL | -30% | orders | 4 |" in text
    # The comparison section carries the locked base-case totals...
    assert "| Supplier revenue |" in text
    assert "-$3.026B" in text and "-$1.197B" in text
    # ...and the per-firm difference the README quotes for this pair:
    # Qualcomm loses about $883M more at -30% than at -20%.
    assert "| QCOM | -$883" in text


def test_report_is_deterministic_and_writes_to_disk(tmp_path):
    b, _, _ = base_case()
    scenario = base_case_scenario()
    a = scenario_report(b["net"], b["fins"], scenario)
    assert a == scenario_report(b["net"], b["fins"], scenario)
    out = write_report(b["net"], b["fins"], scenario, tmp_path / "r.md")
    assert out.read_text() == a


def test_report_without_base_has_no_comparison_section():
    b, _, _ = base_case()
    text = scenario_report(b["net"], b["fins"], base_case_scenario())
    assert "Comparison with the base case" not in text
