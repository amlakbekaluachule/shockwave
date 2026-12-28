"""Multi-round contagion: hand-computed graphs, closed-form agreement,
damping, and the separation from the locked base case."""
import json
import subprocess
from pathlib import Path

import numpy as np
import pytest

from shockwave.contagion import dollar_impact, propagate, tier_table
from shockwave.engine import Network, Shock

ROOT = Path(__file__).parent.parent
FIN = dict(revenue=1000e6, cogs=600e6, opex=200e6, da=50e6, interest=40e6,
           cash=100e6, debt=500e6, receivables=120e6, inventory=150e6,
           payables=80e6, tax_rate=0.21, cogs_beta=0.7, opex_beta=0.2)


def chain():
    # BIG buys from MID (50% of MID's sales), MID buys from SMALL (40%).
    W = np.zeros((3, 3)); W[1, 0], W[2, 1] = .5, .4
    return Network(["BIG", "MID", "SMALL"], W, [0.8] * 3)


def test_chain_by_hand():
    prop = propagate(chain(), [Shock("BIG", -.2)])
    # Round 1: MID loses 50% x 20% = 10% of sales. SMALL untouched.
    # Round 2: MID cuts its own orders 10%, so SMALL loses 40% x 10% = 4%.
    # Round 3 would need SMALL to pass a cut on; it has no suppliers here.
    assert prop.n_rounds == 2
    assert prop.rounds[0] == pytest.approx([0, -.10, 0])
    assert prop.rounds[1] == pytest.approx([0, 0, -.04])
    assert prop.total == pytest.approx([0, -.10, -.04])
    assert prop.shocked == ["BIG"]


def test_shocked_firm_does_not_relay_its_own_sales_loss():
    # A sells half its output to B, B sells half to A. A is shocked.
    W = np.zeros((2, 2)); W[0, 1], W[1, 0] = .5, .5
    net = Network(["A", "B"], W, [1.0, 1.0])
    prop = propagate(net, [Shock("A", -.2)])
    # Round 1: B loses 0.5 x 20% = 10%. Round 2: A, as B's supplier,
    # loses 0.5 x 10% = 5%. There is no round 3: A's orders are imposed
    # at -20%, so A's sales loss does not cut A's orders a second time.
    assert prop.n_rounds == 2
    assert prop.total == pytest.approx([-.05, -.10])


def test_cycle_between_unshocked_firms_is_geometric():
    # C is shocked; A and B sell 30% to C and 50% to each other.
    W = np.zeros((3, 3))
    W[0, 2], W[0, 1] = .3, .5   # A sells to C and to B
    W[1, 2], W[1, 0] = .3, .5   # B sells to C and to A
    net = Network(["A", "B", "C"], W, [1.0] * 3)
    prop = propagate(net, [Shock("C", -.2)])
    # Each round is half the previous: total = -.06 * (1 + .5 + .25 + ...)
    assert prop.total[0] == pytest.approx(-.12, abs=1e-9)
    assert prop.total[1] == pytest.approx(-.12, abs=1e-9)
    assert prop.n_rounds > 10  # the geometric tail takes many rounds


def test_iterative_matches_closed_form_on_random_graphs():
    rng = np.random.default_rng(4)
    for trial in range(5):
        n = 6
        W = rng.random((n, n)) * 0.3
        W[rng.random((n, n)) < 0.5] = 0.0
        W = W / np.maximum(W.sum(axis=1, keepdims=True), 1.05)  # rows sum < 1
        net = Network([f"F{i}" for i in range(n)], W, [1.0] * n)
        damping = 0.4 + 0.1 * trial
        prop = propagate(net, [Shock("F0", -.25), Shock("F3", -.1)],
                         damping=damping)
        assert prop.total == pytest.approx(prop.closed_form, abs=1e-8)


def test_damping_scales_the_second_round():
    net = chain()
    full = propagate(net, [Shock("BIG", -.2)], damping=1.0)
    half = propagate(net, [Shock("BIG", -.2)], damping=0.5)
    zero = propagate(net, [Shock("BIG", -.2)], damping=0.0)
    assert half.total[2] == pytest.approx(0.5 * full.total[2])
    assert half.total[1] == pytest.approx(full.total[1])  # round 1 undamped
    assert zero.n_rounds == 1 and zero.total[2] == 0.0
    with pytest.raises(ValueError):
        propagate(net, [Shock("BIG", -.2)], damping=1.5)


def test_demand_shocks_are_refused():
    with pytest.raises(ValueError):
        propagate(chain(), [Shock("BIG", -.2, kind="demand")])


def test_zero_shock_and_tiers():
    net = chain()
    prop = propagate(net, [Shock("BIG", 0.0)])
    assert prop.total == pytest.approx([0, 0, 0])
    prop = propagate(net, [Shock("BIG", -.2)])
    tiers = tier_table(net, prop)
    assert [(t["tier"], t["firms"]) for t in tiers] == [(1, ["MID"]), (2, ["SMALL"])]


def test_propagate_raises_instead_of_truncating_silently():
    # The geometric cycle needs ~40 rounds to fall below tol; a budget
    # of 5 must fail loudly rather than return a truncated total that
    # disagrees with the closed form.
    W = np.zeros((3, 3))
    W[0, 2], W[0, 1] = .3, .5
    W[1, 2], W[1, 0] = .3, .5
    net = Network(["A", "B", "C"], W, [1.0] * 3)
    with pytest.raises(RuntimeError):
        propagate(net, [Shock("C", -.2)], max_rounds=5)


def test_dollar_impact_with_zero_revenue_firms():
    # Deviations without dollars: the second-order share is undefined
    # and reported as 0, not a ZeroDivisionError.
    net = chain()
    fins = {"MID": {**FIN, "revenue": 0.0}, "SMALL": {**FIN, "revenue": 0.0}}
    out = dollar_impact(net, fins, [Shock("BIG", -.2)])
    assert out["total_revenue_change"] == 0.0
    assert out["second_order_share"] == 0.0
    assert {r["ticker"] for r in out["companies"]} == {"MID", "SMALL"}


def test_dollar_impact_splits_direct_and_indirect():
    net = chain()
    out = dollar_impact(net, {"MID": FIN, "SMALL": FIN}, [Shock("BIG", -.2)])
    # MID: -10% of $1000M = -$100M, all direct. SMALL: -4% = -$40M, all
    # indirect. The shocked firm itself is never counted as a victim.
    assert out["direct_revenue_change"] == pytest.approx(-100e6)
    assert out["indirect_revenue_change"] == pytest.approx(-40e6)
    assert out["total_revenue_change"] == pytest.approx(-140e6)
    assert out["second_order_share"] == pytest.approx(40 / 140)
    assert [r["ticker"] for r in out["companies"]] == ["MID", "SMALL"]
    assert out["companies"][1]["rounds_to_90pct"] == 2


def test_real_network_second_order_is_real_but_not_the_headline():
    from shockwave.graph import build
    b = build("2026-12-26")
    out = dollar_impact(b["net"], b["fins"], [Shock("AAPL", -.20)])
    # Direct round is the same order of magnitude as the engine's locked
    # base case (-$3.03B), and rounds after the first add a real, smaller
    # amount on top.  The engine's figure stays the headline; this test
    # pins only the relationship, not a new headline.
    assert out["direct_revenue_change"] < -2.5e9
    assert out["total_revenue_change"] < out["direct_revenue_change"]
    assert 0 < out["second_order_share"] < 0.5
    assert out["rounds"] >= 2


def test_browser_contagion_matches_python():
    net = chain()
    fins = {"MID": FIN, "SMALL": FIN}
    want = dollar_impact(net, fins, [Shock("BIG", -.2)])
    links = [{"s": 1, "c": 0, "w": .5}, {"s": 2, "c": 1, "w": .4}]
    payload = {"net": {"ids": net.ids, "links": links}, "fins": fins}
    js = """
      const {ShockwaveContagion: C} = require(process.argv[1]);
      const c = JSON.parse(require('fs').readFileSync(0));
      const shocks = [{company: 'BIG', size: -.2, kind: 'orders', quarters: 4}];
      console.log(JSON.stringify(C.dollarImpact(c.net, c.fins, shocks, 1.0)));"""
    got = json.loads(subprocess.run(
        ["node", "-e", js, str(ROOT / "web/contagion.js")],
        input=json.dumps(payload), capture_output=True, text=True,
        check=True).stdout)
    assert got["total_revenue_change"] == pytest.approx(want["total_revenue_change"])
    assert got["second_order_share"] == pytest.approx(want["second_order_share"])
    assert got["rounds"] == want["rounds"]
