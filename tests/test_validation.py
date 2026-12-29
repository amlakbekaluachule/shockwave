"""Input validation at the engine boundary.

The engine used to accept inputs whose meaning it could not honour
and answer anyway: a shock with negative duration sliced
``[:negative]`` and silently applied to all but the last quarters, a
NaN revenue share passed every check (NaN is neither negative nor
part of a total over 100%) and turned every result NaN, a zero
horizon reported zero revenue change but a nonzero cash change read
off the *last* quarter's paths, and out-of-range rates (theta,
same_quarter) produced plausible-looking nonsense.  Each case now
fails at construction or entry with a ValueError naming the input.
"""
import numpy as np
import pytest

from shockwave.engine import (Network, Params, Shock, attribute,
                              financials, run, simulate)
from shockwave.persistence import Scenario

FIN = {"revenue": 1000.0, "cogs": 500.0, "opex": 200.0, "da": 10.0,
       "interest": 5.0, "cash": 100.0, "debt": 50.0, "receivables": 100.0,
       "inventory": 80.0, "payables": 60.0, "tax_rate": 0.21,
       "cogs_beta": 0.8, "opex_beta": 0.5}


def net():
    return Network(["A", "B"], np.array([[0.0, 0.0], [0.5, 0.0]]),
                   np.array([1.0, 1.0]))


def test_negative_shock_quarters_rejected():
    # Before the fix this applied the shock to all but the last
    # quarter (a slice with a negative stop), moving B's sales.
    with pytest.raises(ValueError, match="quarters"):
        Shock("A", -0.2, "orders", -1)


def test_zero_shock_quarters_is_a_noop():
    p = simulate(net(), [Shock("A", -0.2, "orders", 0)], Params(quarters=4))
    assert (p.sales == 1.0).all()


def test_nonfinite_shock_size_rejected():
    with pytest.raises(ValueError, match="finite"):
        Shock("A", float("nan"))
    with pytest.raises(ValueError, match="finite"):
        Shock("A", float("inf"))


def test_unknown_shock_kind_rejected_at_construction():
    with pytest.raises(ValueError, match="kind"):
        Shock("A", -0.2, "embargo")


def test_params_rates_must_be_shares():
    with pytest.raises(ValueError, match="theta"):
        Params(theta=-0.1)
    with pytest.raises(ValueError, match="theta"):
        Params(theta=1.5)
    with pytest.raises(ValueError, match="same_quarter"):
        Params(same_quarter=1.2)
    with pytest.raises(ValueError, match="same_quarter"):
        Params(same_quarter=float("nan"))
    # The boundaries are real settings, not errors: theta = 1 is the
    # CLI's severe mode and same_quarter = 1 is used across the suite.
    Params(theta=1.0, same_quarter=1.0)
    Params(theta=0.0, same_quarter=0.0)


def test_params_quarters_at_least_one():
    with pytest.raises(ValueError, match="quarters"):
        Params(quarters=0)


def test_network_rejects_nonfinite_shares():
    with pytest.raises(ValueError, match="finite"):
        Network(["A", "B"], np.array([[0.0, np.nan], [0.5, 0.0]]),
                np.array([1.0, 1.0]))
    with pytest.raises(ValueError, match="finite"):
        Network(["A", "B"], np.array([[0.0, 0.0], [0.5, 0.0]]),
                np.array([np.inf, 1.0]))


def test_network_rejects_negative_inventory_quarters():
    with pytest.raises(ValueError, match="inventory"):
        Network(["A", "B"], np.array([[0.0, 0.0], [0.5, 0.0]]),
                np.array([-1.0, 1.0]))


def test_network_rejects_shape_mismatch_and_duplicate_ids():
    with pytest.raises(ValueError, match="square"):
        Network(["A", "B"], np.zeros((2, 3)), np.array([1.0, 1.0]))
    with pytest.raises(ValueError, match="one entry per company"):
        Network(["A", "B"], np.zeros((2, 2)), np.array([1.0]))
    with pytest.raises(ValueError, match="unique"):
        Network(["A", "A"], np.zeros((2, 2)), np.array([1.0, 1.0]))


def test_zero_horizon_rejected_not_wrapped():
    # Before the fix, horizon=0 summed zero quarters of revenue change
    # but read working capital off sales[-1], the final quarter.
    fins = {"A": dict(FIN), "B": dict(FIN)}
    with pytest.raises(ValueError, match="horizon"):
        run(net(), fins, [Shock("A", -0.2)], Params(quarters=4), horizon=0)
    with pytest.raises(ValueError, match="horizon"):
        financials(FIN, np.ones(4), np.ones(4), np.ones(4), 1.0, horizon=0)
    paths = simulate(net(), [Shock("A", -0.2)], Params(quarters=4))
    with pytest.raises(ValueError, match="horizon"):
        attribute(net(), paths, "B", horizon=0)


def test_scenario_file_rejects_bad_duration_and_horizon():
    base = {"name": "x", "shocks": [{"company": "A", "size": -0.2}]}
    bad = {**base, "shocks": [{"company": "A", "size": -0.2, "quarters": -1}]}
    with pytest.raises(ValueError, match="quarters"):
        Scenario.from_dict(bad)
    with pytest.raises(ValueError, match="horizon"):
        Scenario.from_dict({**base, "horizon": 0})
    with pytest.raises(ValueError, match="theta"):
        Scenario.from_dict({**base, "params": {"theta": 5.0}})
