"""Hardening for the additive modules and the CLI.

Each test pins a wrong answer the code used to give, not just a
crash: a joint shock naming one company twice reported a fabricated
positive "interaction" (the standalone table is keyed by company, so
the duplicate was summed once while the engine merged it), the
Leontief helper surfaced a raw linear-algebra error for the one
network shape where all-paths influence is genuinely unbounded,
contagion with damping 0 and a one-round budget claimed a shock that
provably goes nowhere "did not die out", the FX channel let NaN
moves and shares through every check (NaN fails all comparisons),
tail metrics did the same, and the CLI printed joint-tail losses
with the wrong sign ("loss -$7.2B").
"""
import numpy as np
import pytest

from shockwave.advanced import leontief
from shockwave.cli import main
from shockwave.contagion import propagate
from shockwave.engine import Network, Shock
from shockwave.fx import fx_adjust
from shockwave.scenarios import joint, tail_metrics

FIN = {"revenue": 1000.0, "cogs": 500.0, "opex": 200.0, "da": 10.0,
       "interest": 5.0, "cash": 100.0, "debt": 50.0, "receivables": 100.0,
       "inventory": 80.0, "payables": 60.0, "tax_rate": 0.21,
       "cogs_beta": 0.8, "opex_beta": 0.5}


def net():
    # A sells to nobody named; B sells half its revenue to A; C to B.
    return Network(["A", "B", "C"],
                   np.array([[0.0, 0.0, 0.0],
                             [0.5, 0.0, 0.0],
                             [0.0, 0.4, 0.0]]),
                   np.array([1.0, 1.0, 1.0]))


def fins():
    return {k: dict(FIN) for k in ("A", "B", "C")}


def test_joint_rejects_a_company_shocked_twice():
    with pytest.raises(ValueError, match="one shock per company"):
        joint(net(), fins(), [Shock("A", -0.2), Shock("A", -0.3)])


def test_joint_still_reports_interaction_for_distinct_companies():
    out = joint(net(), fins(), [Shock("A", -0.2), Shock("B", -0.2, "demand")])
    assert set(out["standalone"]) == {"A", "B"}
    assert out["total"]["revenue_change"] < 0


def test_leontief_closed_loop_is_a_plain_explanation():
    loop = Network(["A", "B"], np.array([[0.0, 1.0], [1.0, 0.0]]),
                   np.array([1.0, 1.0]))
    with pytest.raises(ValueError, match="closed loop"):
        leontief(loop)


def test_contagion_zero_damping_dies_out_with_one_round_budget():
    prop = propagate(net(), [Shock("A", -0.2)], damping=0.0, max_rounds=1)
    assert prop.n_rounds == 1
    assert np.allclose(prop.total, prop.rounds[0])
    assert np.allclose(prop.total, prop.closed_form)


def test_contagion_rejects_bad_iteration_controls():
    with pytest.raises(ValueError, match="max_rounds"):
        propagate(net(), [Shock("A", -0.2)], max_rounds=0)
    with pytest.raises(ValueError, match="tol"):
        propagate(net(), [Shock("A", -0.2)], tol=0.0)


def test_fx_rejects_nonfinite_moves_and_shares():
    with pytest.raises(ValueError, match="finite"):
        fx_adjust(net(), fins(), [Shock("A", -0.2)],
                  moves={"EUR": float("nan")},
                  exposures={"B": {"EUR": 0.5}})
    with pytest.raises(ValueError, match="finite"):
        fx_adjust(net(), fins(), [Shock("A", -0.2)],
                  moves={"EUR": -0.1},
                  exposures={"B": {"EUR": float("inf")}})


def test_tail_metrics_rejects_nonfinite_losses():
    with pytest.raises(ValueError, match="finite"):
        tail_metrics([1.0, 2.0, float("nan")])


def test_cli_rejects_out_of_range_cut_and_duration(capsys):
    assert main(["--cut", "150"]) == 2
    assert main(["--cut", "-5"]) == 2
    assert main(["--quarters", "0"]) == 2
    assert "between 0 and 100" in capsys.readouterr().err


def test_cli_joint_tail_prints_losses_as_positive(capsys):
    rc = main(["--customer", "AAPL,MSFT", "--cut", "30",
               "--joint-tail", "5"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "loss -$" not in out
    assert "loss $" in out
