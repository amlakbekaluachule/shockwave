"""The FX channel: off means the base case, bit for bit; on means a
translation adjustment on scenario levels, computable by hand."""
import numpy as np
import pytest

from shockwave.engine import Network, Params, Shock, run
from shockwave.fx import fx_adjust

from test_base_case import CALIBRATED, base_case

FIN = dict(revenue=1000e6, cogs=600e6, opex=200e6, da=50e6, interest=40e6,
           cash=100e6, debt=500e6, receivables=120e6, inventory=150e6,
           payables=80e6, tax_rate=0.21, cogs_beta=0.7, opex_beta=0.2)


def customer_and_supplier():
    # The shocked customer has financials too, so the totals'
    # exclusion of it is observable.
    ids = ["C1", "S"]
    W = np.zeros((2, 2)); W[1, 0] = .4
    return Network(ids, W, [0.8] * 2), {"C1": FIN, "S": FIN}


def test_off_means_base_engine_exactly():
    net, fins = customer_and_supplier()
    shocks = [Shock("C1", -0.2)]
    plain = run(net, fins, shocks)
    for kw in ({}, {"moves": {"EUR": 0.10}},
               {"exposures": {"S": {"EUR": 0.5}}},
               {"moves": {"EUR": 0.0}, "exposures": {"S": {"EUR": 0.5}}}):
        out = fx_adjust(net, fins, shocks, **kw)
        for k in fins:
            assert out["companies"][k]["fx_revenue_component"] == 0.0
            assert out["companies"][k]["revenue_change_total"] == \
                plain[k]["revenue_change"]
        assert out["totals"]["revenue_change_total"] == \
            out["totals"]["revenue_change"]


def test_translation_by_hand():
    net, fins = customer_and_supplier()
    out = fx_adjust(net, fins, [Shock("C1", -0.2)],
                    moves={"EUR": 0.10}, exposures={"S": {"EUR": 0.5}})
    s = out["companies"]["S"]
    level = s["revenue_base"] + s["revenue_change"]
    assert s["fx_weighted_move"] == pytest.approx(0.05)
    assert s["fx_revenue_component"] == pytest.approx(level * 0.05)
    assert s["revenue_change_total"] == pytest.approx(
        s["revenue_change"] + level * 0.05)
    # A rising euro claws back part of the shock's revenue loss.
    assert s["revenue_change"] < s["revenue_change_total"] < 0
    # The unexposed customer is untouched.
    assert out["companies"]["C1"]["fx_revenue_component"] == 0.0


def test_falling_currency_deepens_the_loss_and_currencies_combine():
    net, fins = customer_and_supplier()
    down = fx_adjust(net, fins, [Shock("C1", -0.2)],
                     moves={"EUR": -0.10}, exposures={"S": {"EUR": 0.5}})
    assert down["companies"]["S"]["revenue_change_total"] < \
        down["companies"]["S"]["revenue_change"]
    both = fx_adjust(net, fins, [Shock("C1", -0.2)],
                     moves={"EUR": 0.10, "JPY": -0.05},
                     exposures={"S": {"EUR": 0.3, "JPY": 0.2}})
    # 0.3 * +10% + 0.2 * -5% = +2% weighted move.
    assert both["companies"]["S"]["fx_weighted_move"] == pytest.approx(0.02)


def test_totals_exclude_the_orders_customer():
    net, fins = customer_and_supplier()
    out = fx_adjust(net, fins, [Shock("C1", -0.2)],
                    moves={"EUR": 0.10},
                    exposures={"S": {"EUR": 0.5}, "C1": {"EUR": 0.5}})
    s = out["companies"]["S"]
    assert out["totals"]["revenue_change_total"] == \
        s["revenue_change_total"]
    assert out["totals"]["fx_revenue_component"] == \
        s["fx_revenue_component"]


def test_validation():
    net, fins = customer_and_supplier()
    with pytest.raises(ValueError):
        fx_adjust(net, fins, [Shock("C1", -0.2)], moves={"EUR": 0.1},
                  exposures={"S": {"EUR": 0.7, "JPY": 0.5}})   # 120%
    with pytest.raises(ValueError):
        fx_adjust(net, fins, [Shock("C1", -0.2)], moves={"EUR": 0.1},
                  exposures={"S": {"EUR": -0.1}})              # negative
    with pytest.raises(ValueError):
        fx_adjust(net, fins, [Shock("C1", -0.2)], moves={"EUR": -1.0},
                  exposures={"S": {"EUR": 0.5}})              # -100%
    with pytest.raises(ValueError):
        fx_adjust(net, fins, [Shock("C1", -0.2)], moves={"EUR": 0.1},
                  exposures={"GHOST": {"EUR": 0.5}})          # no such firm


def test_real_snapshot_default_off_is_the_locked_base_case():
    b, _, _ = base_case()
    out = fx_adjust(b["net"], b["fins"], [Shock("AAPL", -0.20)], CALIBRATED)
    t = out["totals"]
    assert t["revenue_change_total"] == pytest.approx(-3025884085.97, abs=1.0)
    assert t["ebit_change_total"] == pytest.approx(-1196622373.93, abs=1.0)
    assert t["fx_revenue_component"] == 0.0
    assert t["suppliers_hit"] == 5


def test_real_snapshot_with_an_assumed_fx_layer():
    b, _, _ = base_case()
    # Purely illustrative assumption, labelled as one in the output:
    # half of Qualcomm's revenue in euros, euro down 10%.
    out = fx_adjust(b["net"], b["fins"], [Shock("AAPL", -0.20)], CALIBRATED,
                    moves={"EUR": -0.10}, exposures={"QCOM": {"EUR": 0.5}})
    q = out["companies"]["QCOM"]
    assert q["revenue_change"] == pytest.approx(-1766986452.00, abs=1.0)
    assert q["fx_weighted_move"] == pytest.approx(-0.05)
    assert q["revenue_change_total"] < q["revenue_change"]
    assert out["fx_is_assumption"] is True
    # Nobody else's numbers move.
    assert out["companies"]["SWKS"]["fx_revenue_component"] == 0.0
