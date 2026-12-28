"""The casebook must agree with the backtest file it quotes -- including
the misses -- and must not quietly improve them."""
import json

import pytest

from shockwave.casebook import format_casebook, load_cases, summary
from shockwave.graph import DATA


def test_cases_match_the_backtest_file_exactly():
    bt = json.loads((DATA / "backtest.json").read_text())
    tiers = {e["id"]: e for e in bt["tiers"]}
    for c in load_cases():
        row = next(r for r in tiers[c["episode"]]["rows"]
                   if r["supplier"] == c["supplier"])
        assert c["model"] == float(row["model"])
        assert c["actual"] == float(row["actual"])
        assert c["error"] == pytest.approx(c["model"] - c["actual"])


def test_the_documented_ultra_clean_miss_is_kept_visible():
    case = next(c for c in load_cases()
                if c["episode"] == "memory2023" and c["supplier"] == "UCTT")
    # The README's honest miss: sales fell 27%, the model said 10%.
    assert case["actual"] == pytest.approx(-0.27, abs=0.01)
    assert case["model"] == pytest.approx(-0.10, abs=0.01)
    assert case["verdict"] == "understated the loss"
    assert case["abs_error"] > 0.15


def test_both_error_directions_are_represented():
    cases = load_cases()
    assert len(cases) == 4
    s = summary(cases)
    assert s["understatements"] == 3
    assert s["overstatements"] == 1
    over = next(c for c in cases if c["verdict"] == "overstated the loss")
    assert over["supplier"] == "UCTT" and over["episode"] == "memory2019"
    assert over["model"] < over["actual"] < 0


def test_the_intel_pc_slump_case_is_in_at_full_size():
    case = next(c for c in load_cases()
                if c["episode"] == "pc2023" and c["supplier"] == "INTC")
    # The largest miss in the book: the model said -4%, sales fell 24%.
    assert case["model"] == pytest.approx(-0.042, abs=0.005)
    assert case["actual"] == pytest.approx(-0.240, abs=0.005)
    assert case["verdict"] == "understated the loss"
    assert case["abs_error"] > 0.15
    s = summary(load_cases())
    assert s["worst_case"] == case["label"]


def test_format_keeps_the_miss_in_plain_text():
    text = format_casebook()
    assert "Ultra Clean" in text
    assert "-26.9%" in text or "-27" in text     # what actually happened
    assert "understated the loss" in text
    assert "Nothing here is tuned" in text
