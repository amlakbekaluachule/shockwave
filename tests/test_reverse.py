"""Reverse stress testing: solve for the cut that hits a loss target."""
import numpy as np
import pytest

from shockwave.advanced import _totals
from shockwave.engine import Network, Params, Shock, run
from shockwave.reverse import reverse_stress

from test_base_case import CALIBRATED, base_case

FIN = dict(revenue=1000e6, cogs=600e6, opex=200e6, da=50e6, interest=40e6,
           cash=100e6, debt=500e6, receivables=120e6, inventory=150e6,
           payables=80e6, tax_rate=0.21, cogs_beta=0.7, opex_beta=0.2)


def shared_supplier():
    # One supplier selling 40% to each of two customers.
    ids = ["C1", "C2", "S"]
    W = np.zeros((3, 3)); W[2, 0], W[2, 1] = .4, .4
    return Network(ids, W, [0.8] * 3), {"S": FIN}


def forward(net, fins, company, cut, p=Params()):
    t = _totals(run(net, fins, [Shock(company, -cut)], p), {company})
    return t["revenue_change"]


def test_solves_back_the_cut_that_made_the_target():
    net, fins = shared_supplier()
    target = forward(net, fins, "C1", 0.30)
    out = reverse_stress(net, fins, Shock("C1", 0.0), target)
    assert out["reachable"]
    assert out["cut"] == pytest.approx(0.30, abs=1e-3)
    assert out["shock_size"] == pytest.approx(-out["cut"])
    assert out["achieved_revenue_change"] == pytest.approx(target, abs=1e5)


def test_solution_verifies_against_the_forward_model():
    net, fins = shared_supplier()
    out = reverse_stress(net, fins, Shock("C1", 0.0), -150e6)
    assert out["reachable"]
    check = forward(net, fins, "C1", out["cut"])
    assert check == pytest.approx(-150e6, abs=1e5)
    assert out["evaluations"] < 60


def test_unreachable_target_reports_the_worst_case():
    net, fins = shared_supplier()
    out = reverse_stress(net, fins, Shock("C1", 0.0), -1e15)
    assert not out["reachable"]
    assert out["cut"] == 1.0
    # What it reports as achievable is exactly the forward run at 100%.
    assert out["achieved_revenue_change"] == pytest.approx(
        forward(net, fins, "C1", 1.0))


def test_zero_target_and_bad_inputs():
    net, fins = shared_supplier()
    out = reverse_stress(net, fins, Shock("C1", 0.0), 0.0)
    assert out["reachable"] and out["cut"] == 0.0
    assert out["achieved_revenue_change"] == 0.0
    with pytest.raises(ValueError):
        reverse_stress(net, fins, Shock("C1", 0.0), 5e6)      # a gain
    with pytest.raises(ValueError):
        reverse_stress(net, fins, Shock("NOPE", 0.0), -5e6)   # no such firm
    with pytest.raises(ValueError):
        reverse_stress(net, fins, Shock("C1", 0.0), -5e6, max_cut=1.5)


def test_kind_and_duration_come_from_the_template():
    net, fins = shared_supplier()
    target = forward(net, fins, "C1", 0.25)
    out = reverse_stress(net, fins, Shock("C1", 0.0, kind="demand",
                                          quarters=2), target)
    # A two-quarter demand shock is a different animal from the
    # four-quarter orders cut that made the target, so the solver must
    # find a different (larger) cut -- proof the template is honoured.
    assert out["kind"] == "demand"
    assert out["reachable"] and out["cut"] != pytest.approx(0.25, abs=1e-3)


def test_real_snapshot_recovers_the_base_case_cut():
    b, _, totals = base_case()
    out = reverse_stress(b["net"], b["fins"], Shock("AAPL", 0.0),
                         totals["revenue_change"], CALIBRATED)
    assert out["reachable"]
    assert out["cut"] == pytest.approx(0.20, abs=2e-3)


def test_real_snapshot_five_billion_loss():
    b, _, _ = base_case()
    out = reverse_stress(b["net"], b["fins"], Shock("AAPL", 0.0),
                         -5e9, CALIBRATED)
    assert out["reachable"]
    assert 0.20 < out["cut"] < 1.0
    check = forward(b["net"], b["fins"], "AAPL", out["cut"], CALIBRATED)
    assert check == pytest.approx(-5e9, abs=2e5)
    # $5B of revenue loss comes with more than the base case's profit hit.
    assert out["ebit_change"] < -1196622373.93
