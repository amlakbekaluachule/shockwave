import numpy as np
import pytest
from shockwave.engine import Network, Params, Shock, financials, run, simulate

FIN = dict(revenue=1000, cogs=600, opex=200, da=50, interest=40, cash=100, debt=500,
           receivables=120, inventory=150, payables=80, tax_rate=0.21, cogs_beta=0.7, opex_beta=0.2)


def chain(inv=0.0):
    # BIG buys from MID (50% of its sales), MID buys from SMALL (40% of its sales)
    W = np.zeros((3, 3)); W[1, 0], W[2, 1] = .5, .4
    return Network(["BIG", "MID", "SMALL"], W, [inv] * 3)


def test_no_shock_changes_nothing():
    p = simulate(chain(1.0), [])
    assert np.allclose(p.sales, 1) and np.allclose(p.orders, 1)


def test_hand_calculated_chain_without_inventory():
    p = simulate(chain(), [Shock("BIG", -.2)], Params(same_quarter=1))
    assert np.allclose(p.sales[0], [1, .9, .96])      # 50% of 20%, then 40% of that
    assert np.allclose(p.sales[4], 1)                 # shock lasts four quarters


def test_inventory_amplifies_by_hand():
    p = simulate(chain(1.0), [Shock("BIG", -.2)], Params(theta=.5, same_quarter=1))
    # MID sells .9, wants .9 of stock, holds 1.0 -> orders .9 + .5*(.9-1) = .85
    assert p.orders[0, 1] == pytest.approx(.85)
    assert p.sales[0, 2] == pytest.approx(1 - .4 * .15)


def test_inventory_balances_every_quarter():
    net = chain(.8); p = simulate(net, [Shock("BIG", -.3, "demand", 3)])
    before = np.vstack([net.inv_quarters, p.inventory[:-1]])
    assert np.allclose(p.inventory, before + p.orders - p.sales)


def test_bigger_shock_hurts_more_and_orders_never_negative():
    a = simulate(chain(2), [Shock("BIG", -.2)]).sales
    b = simulate(chain(2), [Shock("BIG", -1.0)])
    assert (b.sales[:4] <= a[:4] + 1e-12).all() and (b.orders >= 0).all()


def test_two_companies_buying_from_each_other_settles():
    net = Network(["A", "B"], [[0, .6], [.6, 0]], [.7, .7])
    p = simulate(net, [Shock("A", -.3, "demand")])
    assert np.isfinite(p.sales).all() and p.sales[0, 1] < 1


def test_shares_above_100_percent_rejected():
    with pytest.raises(ValueError):
        Network(["A", "B", "C"], [[0, .6, .6], [0] * 3, [0] * 3], [1] * 3)


def test_income_statement_by_hand():
    s = np.full(4, .9)
    r = financials(FIN, s, s, s, 1.0)
    assert r["revenue_change"] == pytest.approx(-100)
    assert r["ebit_change"] == pytest.approx(-100 + 600 * .7 * .1 + 200 * .2 * .1)   # -54
    assert r["coverage_base"] == 5 and r["coverage_new"] == pytest.approx(146 / 40)
    # after-tax loss -42.66, receivables +12, stock +15, payables -8
    assert r["cash_change"] == pytest.approx(-54 * .79 + 12 + 15 - 8)
    assert r["net_debt_new"] == pytest.approx(400 - r["cash_change"])


def test_overlapping_orders_shocks_take_the_largest_cut():
    # Two orders shocks on one firm: the engine must impose the larger
    # cut in every overlapping quarter, whichever order they are listed
    # in -- contagion._imposed documents exactly this of the engine.
    net = chain(1.0)
    both = simulate(net, [Shock("BIG", -.1), Shock("BIG", -.3)])
    biggest = simulate(net, [Shock("BIG", -.3)])
    smallest = simulate(net, [Shock("BIG", -.1)])
    assert np.allclose(both.sales, biggest.sales)
    assert np.allclose(both.orders, biggest.orders)
    assert not np.allclose(both.sales, smallest.sales)
    flipped = simulate(net, [Shock("BIG", -.3), Shock("BIG", -.1)])
    assert np.allclose(flipped.sales, biggest.sales)


def test_zero_revenue_firm_does_not_crash():
    # A firm with financials but no revenue: margins are undefined
    # (None), not a ZeroDivisionError.
    net = chain(1.0)
    broke = {**FIN, "revenue": 0.0}
    r = run(net, {"MID": broke}, [Shock("BIG", -.2)])
    assert r["MID"]["revenue_change"] == 0.0
    assert r["MID"]["gross_margin_base"] is None
    assert r["MID"]["op_margin_base"] is None


def test_customer_attribution_adds_up():
    net = chain(1.0)
    r = run(net, {"MID": FIN, "SMALL": FIN}, [Shock("BIG", -.2)])
    for k in r:
        assert sum(r[k]["by_customer"].values()) == pytest.approx(r[k]["revenue_change_pct"])
    assert r["MID"]["indirect_change"] == pytest.approx(0)
    assert r["SMALL"]["direct_change"] == 0 and r["SMALL"]["indirect_change"] < 0
