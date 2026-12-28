"""Scenario persistence: the round trip must be lossless, and the
diff must be arithmetic on the two runs, nothing more."""
import json

import numpy as np
import pytest

from shockwave.engine import Network, Params, Shock
from shockwave.persistence import (Scenario, diff_results, diff_scenarios,
                                   load_scenario, run_scenario, save_scenario)

FIN = dict(revenue=1000e6, cogs=600e6, opex=200e6, da=50e6, interest=40e6,
           cash=100e6, debt=500e6, receivables=120e6, inventory=150e6,
           payables=80e6, tax_rate=0.21, cogs_beta=0.7, opex_beta=0.2)


def net_and_fins():
    W = np.zeros((3, 3)); W[1, 0], W[2, 1] = .5, .4
    net = Network(["BIG", "MID", "SMALL"], W, [1.0] * 3)
    return net, {"MID": FIN, "SMALL": FIN}


def spec():
    return Scenario(
        name="big-cuts-20",
        shocks=[Shock("BIG", -0.2), Shock("MID", -0.1, "demand", 2)],
        params=Params(theta=0.1, same_quarter=0.8, quarters=8),
        horizon=6, asof="2026-12-26")


def test_round_trip_is_lossless(tmp_path):
    sc = spec()
    path = save_scenario(sc, tmp_path / "s.json")
    back = load_scenario(path)
    assert back == sc
    assert json.loads(path.read_text())["format"] == "shockwave-scenario/1"


def test_round_tripped_scenario_runs_identically(tmp_path):
    net, fins = net_and_fins()
    sc = spec()
    path = save_scenario(sc, tmp_path / "s.json")
    direct = run_scenario(net, fins, sc)
    via_file = run_scenario(net, fins, load_scenario(path))
    assert direct.keys() == via_file.keys()
    for k in direct:
        for f, v in direct[k].items():
            if isinstance(v, float):
                assert via_file[k][f] == v        # bit-for-bit, not approx


def test_load_rejects_bad_files(tmp_path):
    def write(d):
        p = tmp_path / "bad.json"
        p.write_text(json.dumps(d))
        return p

    with pytest.raises(ValueError):
        load_scenario(write({"name": "x"}))                       # no shocks
    with pytest.raises(ValueError):
        load_scenario(write({"name": "x", "shocks": []}))         # empty
    with pytest.raises(ValueError):
        load_scenario(write({"name": "x", "format": "other/9",
                             "shocks": [{"company": "BIG", "size": -0.2}]}))
    with pytest.raises(ValueError):
        load_scenario(write({"name": "x", "shocks": [
            {"company": "BIG", "size": -1.5}]}))                  # size range
    with pytest.raises(ValueError):
        load_scenario(write({"name": "x", "shocks": [
            {"company": "BIG", "size": -0.2, "kind": " embargo"}]}))


def test_run_scenario_names_an_unknown_company():
    net, fins = net_and_fins()
    sc = Scenario("nope", [Shock("ZZZZ", -0.2)])
    with pytest.raises(ValueError, match="ZZZZ"):
        run_scenario(net, fins, sc)


def test_diff_with_itself_is_all_zeroes():
    net, fins = net_and_fins()
    sc = Scenario("base", [Shock("BIG", -0.2)])
    out = diff_scenarios(net, fins, sc, sc)
    assert out["a"] == out["b"] == "base"
    for r in out["firms"]:
        assert r["delta_revenue_change"] == 0.0
        assert r["delta_ebit_change"] == 0.0
        assert r["delta_cash_change"] == 0.0
    assert out["totals"]["revenue_change"] == 0.0


def test_diff_is_arithmetic_and_ordered():
    net, fins = net_and_fins()
    mild = Scenario("mild", [Shock("BIG", -0.1)])
    hard = Scenario("hard", [Shock("BIG", -0.3)])
    out = diff_scenarios(net, fins, mild, hard)
    rows = {r["ticker"]: r for r in out["firms"]}
    # The deeper cut hurts MID (direct) more than SMALL (one hop away),
    # and the rows come out sorted by the size of the revenue swing.
    assert rows["MID"]["delta_revenue_change"] < rows["SMALL"]["delta_revenue_change"] < 0
    assert out["firms"][0]["ticker"] == "MID"
    total = sum(r["delta_revenue_change"] for r in out["firms"])
    assert out["totals"]["revenue_change"] == pytest.approx(total)
    # And the diff really is b - a on the underlying runs.
    ra = run_scenario(net, fins, mild)
    rb = run_scenario(net, fins, hard)
    for k in rows:
        assert rows[k]["delta_revenue_change"] == pytest.approx(
            rb[k]["revenue_change"] - ra[k]["revenue_change"])


def test_diff_results_tolerates_firms_missing_on_one_side():
    rows = diff_results({"A": {"revenue_change": -5.0, "ebit_change": -2.0,
                               "cash_change": 1.0}},
                        {"B": {"revenue_change": -7.0, "ebit_change": -3.0,
                               "cash_change": 0.5}})
    by = {r["ticker"]: r for r in rows}
    assert by["A"]["delta_revenue_change"] == 5.0     # 0 - (-5)
    assert by["B"]["delta_revenue_change"] == -7.0
