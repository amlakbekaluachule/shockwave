"""Advanced analytics: sensitivity, Monte Carlo, systemic ranking, CLI.

Also holds web/advanced.js to parity with shockwave/advanced.py, the same
way test_parity.py does for the base engine.
"""
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from shockwave.advanced import Rng, leontief, monte_carlo, sensitivity, systemic_ranking
from shockwave.engine import Network, Params, Shock, run

ROOT = Path(__file__).parent.parent
FIN = dict(revenue=1000, cogs=600, opex=200, da=50, interest=40, cash=100, debt=500,
           receivables=120, inventory=150, payables=80, tax_rate=0.21,
           cogs_beta=0.7, opex_beta=0.2)


def chain():
    # BIG buys from MID (50% of its sales), MID buys from SMALL (40%).
    W = np.zeros((3, 3)); W[1, 0], W[2, 1] = .5, .4
    return Network(["BIG", "MID", "SMALL"], W, [0.8] * 3), {"MID": FIN, "SMALL": FIN}


def test_rng_is_deterministic_and_sane():
    a, b = Rng(7), Rng(7)
    assert [a.uniform() for _ in range(5)] == [b.uniform() for _ in range(5)]
    draws = [Rng(1).normal() for _ in range(1)] + [x for x in (Rng(2).normal() for _ in range(1))]
    rng = Rng(42)
    sample = [rng.normal(10, 2) for _ in range(4000)]
    assert np.mean(sample) == pytest.approx(10, abs=.15)
    assert np.std(sample) == pytest.approx(2, abs=.15)
    assert Rng(3).normal(5, 0) == 5  # zero sd consumes nothing, returns mu
    assert draws  # smoke


def test_sensitivity_is_monotonic_and_matches_base_at_20():
    net, fins = chain()
    rows = sensitivity(net, fins, [Shock("BIG", -.2)], Params(same_quarter=1),
                       cuts=(.05, .10, .20, .40))
    losses = [r["revenue_change"] for r in rows]
    assert losses == sorted(losses, reverse=True) or losses == sorted(losses)
    assert all(x < 0 for x in losses)
    assert abs(losses[2]) > abs(losses[1]) > abs(losses[0])
    base = run(net, fins, [Shock("BIG", -.2)], Params(same_quarter=1))
    assert rows[2]["revenue_change"] == pytest.approx(
        sum(r["revenue_change"] for r in base.values()))


def test_monte_carlo_zero_uncertainty_collapses_to_base():
    net, fins = chain()
    p = Params(same_quarter=1)
    mc = monte_carlo(net, fins, [Shock("BIG", -.2)], p, draws=25,
                     cut_sd=0, pass_through_sd=0, theta_sd=0, beta_sd=0)
    base = run(net, fins, [Shock("BIG", -.2)], p)
    total = sum(r["revenue_change"] for r in base.values())
    band = mc["total"]["revenue_change"]
    assert band["p5"] == band["p50"] == band["p95"] == pytest.approx(total)
    assert mc["companies"]["MID"]["revenue_change"]["p50"] == pytest.approx(
        base["MID"]["revenue_change"])


def test_monte_carlo_bands_ordered_and_seeded():
    net, fins = chain()
    a = monte_carlo(net, fins, [Shock("BIG", -.2)], draws=300, seed=11)
    b = monte_carlo(net, fins, [Shock("BIG", -.2)], draws=300, seed=11)
    assert a == b  # same seed, same bands
    band = a["total"]["revenue_change"]
    assert band["p5"] <= band["p25"] <= band["p50"] <= band["p75"] <= band["p95"] < 0
    with pytest.raises(ValueError):
        monte_carlo(net, fins, [Shock("BIG", -.2)], draws=0)


def test_leontief_by_hand():
    net, _ = chain()
    L = leontief(net)
    # MID feels 50% of BIG directly; SMALL feels 40% of MID's 50% = 20%.
    assert L[1, 0] == pytest.approx(.5)
    assert L[2, 0] == pytest.approx(.2)
    assert L[0, 0] == pytest.approx(1.0)


def test_systemic_ranking_orders_and_concentration():
    net, fins = chain()
    fins = {k: {**f, "revenue": f["revenue"] * 1e6} for k, f in fins.items()}
    out = systemic_ranking(net, fins, cut=.2, p=Params(same_quarter=1))
    assert [r["customer"] for r in out["customers"]] == ["BIG", "MID"]
    big = out["customers"][0]
    assert big["suppliers_hit"] == 2
    assert big["revenue_at_risk"] == pytest.approx(.5 * 1000e6)
    assert 0 < big["damage_hhi"] < 1
    # Leontief dollars: MID 0.5*1000 + SMALL 0.2*1000, BIG itself excluded.
    assert big["leontief_influence"] == pytest.approx(700e6)
    assert out["suppliers"][0]["supplier"] == "MID"
    assert out["suppliers"][0]["largest_customer"] == "BIG"
    assert out["suppliers"][0]["customer_hhi"] == pytest.approx(.25)


def test_published_base_case_unchanged():
    """The headline must not move: Apple -20%, 5 suppliers, about $3.0B."""
    from shockwave.graph import build
    b = build("2026-12-26")
    r = run(b["net"], b["fins"], [Shock("AAPL", -.20)],
            Params(theta=0.0471, same_quarter=0.9027))
    rows = sorted((k, v) for k, v in r.items() if v["revenue_change"] < -5e4)
    assert len(rows) == 5
    assert sum(v["revenue_change"] for _, v in rows) == pytest.approx(-3.03e9, rel=.01)
    assert sum(v["ebit_change"] for _, v in rows) == pytest.approx(-1.20e9, rel=.01)
    worst_share = min(rows, key=lambda kv: kv[1]["revenue_change_pct"])
    assert worst_share[0] == "CRUS"
    assert worst_share[1]["revenue_change_pct"] == pytest.approx(-.178, abs=.002)


def test_cli_json_and_ranking(capsys):
    from shockwave.cli import main
    assert main(["--customer", "AAPL", "--cut", "20", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["total"]["suppliers_hit"] == 5
    assert out["total"]["revenue_change"] == pytest.approx(-3.03e9, rel=.01)
    assert main(["--customer", "AAPL,MSFT", "--cut", "10",
                 "--sensitivity", "5,10", "--monte-carlo", "50", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert len(out["sensitivity"]) == 2
    assert out["monte_carlo"]["draws"] == 50
    assert main(["--ranking", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["customers"] and out["suppliers"]
    assert main(["--customer", "NOPE"]) == 2


def test_browser_advanced_matches_python():
    net, fins = chain()
    fins = {"BIG": FIN, **fins}
    p = Params(theta=.05, same_quarter=.9, quarters=8)
    shocks = [Shock("BIG", -.2)]
    want_sens = sensitivity(net, fins, shocks, p, cuts=(.1, .2, .3))
    want_mc = monte_carlo(net, fins, shocks, p, draws=60, seed=5)
    want_rank = systemic_ranking(net, fins, cut=.2, p=p)
    links = [{"s": 1, "c": 0, "w": .5}, {"s": 2, "c": 1, "w": .4}]
    payload = {"net": {"ids": net.ids, "inv": [0.8] * 3, "links": links}, "fins": fins}
    js = """
      const {ShockwaveAdvanced: A} = require(process.argv[1]);
      const c = JSON.parse(require('fs').readFileSync(0));
      const p = {theta: .05, sameQuarter: .9, quarters: 8};
      const shocks = [{company: 'BIG', size: -.2, kind: 'orders', quarters: 4}];
      console.log(JSON.stringify({
        sens: A.sensitivity(c.net, c.fins, shocks, p, [.1, .2, .3]),
        mc: A.monteCarlo(c.net, c.fins, shocks, p, {draws: 60, seed: 5}),
        rank: A.systemicRanking(c.net, c.fins, .2, p),
      }));"""
    got = json.loads(subprocess.run(
        ["node", "-e", js, str(ROOT / "web/advanced.js")], input=json.dumps(payload),
        capture_output=True, text=True, check=True).stdout)
    for w, g in zip(want_sens, got["sens"]):
        assert g["revenue_change"] == pytest.approx(w["revenue_change"], rel=1e-9)
    for field in ("p5", "p50", "p95", "mean"):
        assert got["mc"]["total"]["revenue_change"][field] == pytest.approx(
            want_mc["total"]["revenue_change"][field], rel=1e-6), field
        assert got["mc"]["companies"]["MID"]["ebit_change"][field] == pytest.approx(
            want_mc["companies"]["MID"]["ebit_change"][field], rel=1e-6), field
    assert [r["customer"] for r in got["rank"]["customers"]] == \
           [r["customer"] for r in want_rank["customers"]]
    for w, g in zip(want_rank["customers"], got["rank"]["customers"]):
        assert g["revenue_change"] == pytest.approx(w["revenue_change"], rel=1e-9)
        assert g["leontief_influence"] == pytest.approx(w["leontief_influence"], rel=1e-9)
        assert g["damage_hhi"] == pytest.approx(w["damage_hhi"], rel=1e-9)


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
