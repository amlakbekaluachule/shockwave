"""Joint shocks, the Gaussian copula, and tail metrics."""
import numpy as np
import pytest

from shockwave.engine import Network, Params, Shock, run
from shockwave.scenarios import (cholesky, correlated_monte_carlo,
                                 correlated_normals, equicorrelation, joint,
                                 tail_metrics)
from shockwave.advanced import Rng

FIN = dict(revenue=1000e6, cogs=600e6, opex=200e6, da=50e6, interest=40e6,
           cash=100e6, debt=500e6, receivables=120e6, inventory=150e6,
           payables=80e6, tax_rate=0.21, cogs_beta=0.7, opex_beta=0.2)


def two_chains():
    # Two independent chains in one network: A->B and C->D.
    ids = ["A", "B", "C", "D"]
    W = np.zeros((4, 4)); W[1, 0], W[3, 2] = .5, .5
    return Network(ids, W, [0.8] * 4), {"B": FIN, "D": FIN}


def shared_supplier():
    # One supplier selling 40% to each of two customers.
    ids = ["C1", "C2", "S"]
    W = np.zeros((3, 3)); W[2, 0], W[2, 1] = .4, .4
    return Network(ids, W, [0.8] * 3), {"S": FIN}


def test_tail_metrics_by_hand():
    losses = np.arange(1, 101, dtype=float)     # 1..100
    t = tail_metrics(losses)
    assert t["var95"] == pytest.approx(95.05)   # linear-interpolated quantile
    assert t["es95"] == pytest.approx(98.0)     # mean of 96..100
    assert t["var99"] == pytest.approx(99.01)
    assert t["es99"] == pytest.approx(100.0)
    assert t["mean"] == pytest.approx(50.5)
    assert t["max"] == 100.0
    flat = tail_metrics([0.0] * 90 + [10.0] * 10)
    assert flat["var95"] == flat["es95"] == 10.0
    assert flat["mean"] == pytest.approx(1.0)
    with pytest.raises(ValueError):
        tail_metrics([])


def test_cholesky_validates():
    C = equicorrelation(3, 0.5)
    L = cholesky(C)
    assert L @ L.T == pytest.approx(C)
    assert np.allclose(np.diag(C), 1.0)
    with pytest.raises(ValueError):
        cholesky(np.array([[1.0, 2.0], [2.0, 1.0]]))      # not positive definite
    with pytest.raises(ValueError):
        cholesky(np.array([[1.0, 0.5], [0.4, 1.0]]))      # not symmetric
    with pytest.raises(ValueError):
        equicorrelation(3, 1.5)


def test_correlated_normals_seeded_and_actually_correlated():
    C = equicorrelation(2, 0.8)
    a = correlated_normals(Rng(3), C, 50)
    b = correlated_normals(Rng(3), C, 50)
    assert np.array_equal(a, b)                            # same seed, same draws
    big = correlated_normals(Rng(9), C, 4000)
    emp = np.corrcoef(big, rowvar=False)[0, 1]
    assert 0.65 < emp < 0.95                               # centred on 0.8
    indep = correlated_normals(Rng(9), equicorrelation(2, 0.0), 4000)
    assert abs(np.corrcoef(indep, rowvar=False)[0, 1]) < 0.1
    # Each margin stays standard normal under the copula.
    assert big[:, 0].std() == pytest.approx(1.0, abs=0.05)


def test_joint_on_disjoint_chains_has_no_interaction():
    net, fins = two_chains()
    shocks = [Shock("A", -.2), Shock("C", -.2)]
    out = joint(net, fins, shocks, Params(same_quarter=1))
    assert out["interaction"]["revenue_change"] == pytest.approx(0.0, abs=1.0)
    both = run(net, fins, shocks, Params(same_quarter=1))
    assert out["total"]["revenue_change"] == pytest.approx(
        sum(r["revenue_change"] for r in both.values()))
    with pytest.raises(ValueError):
        joint(net, fins, shocks[:1])


def test_joint_hurts_more_than_either_alone():
    net, fins = shared_supplier()
    shocks = [Shock("C1", -.2), Shock("C2", -.2)]
    out = joint(net, fins, shocks, Params(same_quarter=1))
    solo = [out["standalone"][c]["revenue_change"] for c in ("C1", "C2")]
    assert out["total"]["revenue_change"] < min(solo) < 0
    total = out["total"]["revenue_change"]
    parts = sum(solo) + out["interaction"]["revenue_change"]
    assert total == pytest.approx(parts)


def test_correlated_mc_zero_uncertainty_collapses():
    net, fins = shared_supplier()
    shocks = [Shock("C1", -.2), Shock("C2", -.2)]
    mc = correlated_monte_carlo(net, fins, shocks, Params(same_quarter=1),
                                draws=20, seed=5, rho=0.7, cut_sd=0,
                                pass_through_sd=0, theta_sd=0, beta_sd=0)
    point = joint(net, fins, shocks, Params(same_quarter=1))["total"]
    assert mc["total"]["revenue_change"]["p50"] == pytest.approx(
        point["revenue_change"])
    assert all(v == pytest.approx(point["revenue_change"])
               for v in mc["draws_revenue_change"])
    tail = mc["tail"]["revenue_loss"]
    assert tail["var95"] == pytest.approx(-point["revenue_change"])
    assert tail["es95"] == pytest.approx(-point["revenue_change"])


def test_correlated_mc_seeded_reproducible():
    net, fins = shared_supplier()
    shocks = [Shock("C1", -.2), Shock("C2", -.2)]
    a = correlated_monte_carlo(net, fins, shocks, draws=60, seed=11, rho=0.5)
    b = correlated_monte_carlo(net, fins, shocks, draws=60, seed=11, rho=0.5)
    assert a["draws_revenue_change"] == b["draws_revenue_change"]
    assert a["shock_multipliers"] == b["shock_multipliers"]
    c = correlated_monte_carlo(net, fins, shocks, draws=60, seed=12, rho=0.5)
    assert a["draws_revenue_change"] != c["draws_revenue_change"]


def test_correlation_fattens_the_tail():
    # Only the shock sizes are uncertain.  When the two customers' cuts
    # move together, the bad draws stack both cuts at once, so the 95%
    # expected shortfall must be worse than under independence.
    net, fins = shared_supplier()
    shocks = [Shock("C1", -.2), Shock("C2", -.2)]
    kw = dict(draws=400, seed=7, cut_sd=0.3, pass_through_sd=0,
              theta_sd=0, beta_sd=0)
    tied = correlated_monte_carlo(net, fins, shocks, rho=0.9, **kw)
    free = correlated_monte_carlo(net, fins, shocks, rho=0.0, **kw)
    assert tied["tail"]["revenue_loss"]["es95"] > free["tail"]["revenue_loss"]["es95"]
    assert tied["tail"]["revenue_loss"]["es95"] >= tied["tail"]["revenue_loss"]["var95"]


def test_correlated_mc_rejects_mismatched_correlation_matrix():
    # A matrix that is not one row/column per shock used to be accepted
    # silently, its extra components ignored.
    net, fins = shared_supplier()
    shocks = [Shock("C1", -.2), Shock("C2", -.2)]
    with pytest.raises(ValueError):
        correlated_monte_carlo(net, fins, shocks, draws=5, rho=np.eye(3))
    with pytest.raises(ValueError):
        correlated_monte_carlo(net, fins, shocks, draws=5, rho=np.eye(1))


def test_real_joint_shock_apple_and_microsoft():
    from shockwave.graph import build
    b = build("2026-12-26")
    p = Params(theta=0.0471, same_quarter=0.9027)
    out = joint(b["net"], b["fins"],
                [Shock("AAPL", -.20), Shock("MSFT", -.20)], p)
    solo_apple = out["standalone"]["AAPL"]["revenue_change"]
    assert solo_apple == pytest.approx(-3.03e9, rel=.01)   # the locked base case
    assert out["total"]["revenue_change"] < solo_apple     # joint is worse
    assert out["total"]["suppliers_hit"] >= 5
