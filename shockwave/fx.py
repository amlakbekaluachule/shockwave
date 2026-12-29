"""The FX channel: currency moves layered on a shock scenario.

The base model works in volumes: a customer cuts orders, suppliers
sell less.  It is silent about translation -- the fact that a
supplier reporting in dollars but selling in euros gains or loses
reported revenue when the euro moves, even if not one unit changes
hands.  This module adds that channel as an explicit, optional
scenario input, kept strictly separate from the engine:

* ``moves`` -- fractional changes in the dollar value of a currency:
  ``{"EUR": -0.10}`` is the euro falling 10% against the dollar.
* ``exposures`` -- per firm, the share of its revenue denominated in
  each currency: ``{"QCOM": {"EUR": 0.30}}``.

The filings snapshot carries no currency split, so exposures are
*analyst-supplied scenario assumptions*, labelled as such in the
output -- they are not filing data and not estimates this project
makes.  With no moves or no exposures the channel is off and every
number is the base engine's, bit for bit.

Mechanics, stated plainly so the limits are visible: for each firm
the weighted move ``w = sum(share * move)`` revalues the firm's
*scenario-level* revenue and operating profit -- the base level plus
the shock's change -- because translation applies to whatever the
firm actually books under the scenario:

    fx_component   = (base + shock change) * w
    total change   = shock change + fx_component

This is a translation effect only.  It does not change volumes,
orders, inventories or cash flows in the model, and it applies the
same weighted move to profit as to revenue -- an approximation that
ignores the currency mix of the firm's costs, and says so.
"""
from __future__ import annotations

import math

from .advanced import _orders_customers
from .engine import Network, Params, Shock, run


def _weighted_move(ticker: str, exposures: dict[str, dict[str, float]],
                   moves: dict[str, float]) -> float:
    shares = exposures.get(ticker, {})
    total = 0.0
    for ccy, share in shares.items():
        if not math.isfinite(share):
            raise ValueError(f"{ticker}: revenue share for {ccy} "
                             "must be finite")
        if share < 0:
            raise ValueError(f"{ticker}: negative revenue share for {ccy}")
        total += share
    if total > 1.0 + 1e-9:
        raise ValueError(
            f"{ticker}: currency shares add up to {total:.3f} of revenue "
            "(more than 100%)")
    return sum(share * moves.get(ccy, 0.0) for ccy, share in shares.items())


def fx_adjust(net: Network, fins: dict[str, dict], shocks: list[Shock],
              p: Params = Params(),
              moves: dict[str, float] | None = None,
              exposures: dict[str, dict[str, float]] | None = None,
              horizon: int = 4) -> dict:
    """Run a scenario and layer the FX translation channel on top.

    Every company's row keeps the engine's own fields untouched and
    gains ``fx_weighted_move``, ``fx_revenue_component``,
    ``revenue_change_total``, ``fx_ebit_component`` and
    ``ebit_change_total``.  ``totals`` follows the headline
    convention (a company cutting its own orders is not its own
    victim) and reports both the shock-only and FX-inclusive changes.
    """
    moves = dict(moves or {})
    exposures = dict(exposures or {})
    for ccy, move in moves.items():
        if not math.isfinite(move):
            raise ValueError(f"{ccy}: currency move must be finite")
        if move <= -1.0:
            raise ValueError(f"{ccy}: a currency cannot fall more than "
                             "100% against the dollar")
    for ticker in exposures:
        if ticker not in fins:
            raise ValueError(f"exposures name {ticker!r}, which has no "
                             "financials in this snapshot")

    result = run(net, fins, shocks, p, horizon)
    companies = {}
    for k, r in result.items():
        w = _weighted_move(k, exposures, moves)
        rev_level = r["revenue_base"] + r["revenue_change"]
        ebit_level = r["ebit_base"] + r["ebit_change"]
        fx_rev = rev_level * w
        fx_ebit = ebit_level * w
        companies[k] = {**r,
                        "fx_weighted_move": w,
                        "fx_revenue_component": fx_rev,
                        "revenue_change_total": r["revenue_change"] + fx_rev,
                        "fx_ebit_component": fx_ebit,
                        "ebit_change_total": r["ebit_change"] + fx_ebit}

    exclude = _orders_customers(shocks)
    rows = [r for k, r in companies.items() if k not in exclude]
    totals = {
        "revenue_change": sum(r["revenue_change"] for r in rows),
        "ebit_change": sum(r["ebit_change"] for r in rows),
        "fx_revenue_component": sum(r["fx_revenue_component"] for r in rows),
        "fx_ebit_component": sum(r["fx_ebit_component"] for r in rows),
        "revenue_change_total": sum(r["revenue_change_total"] for r in rows),
        "ebit_change_total": sum(r["ebit_change_total"] for r in rows),
        "suppliers_hit": int(sum(1 for r in rows
                                 if r["revenue_change_total"] < -5e4)),
    }
    return {"companies": companies, "totals": totals,
            "moves": moves, "exposures": exposures,
            "fx_is_assumption": True}
