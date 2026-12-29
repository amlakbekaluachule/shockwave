"""Advanced analytics on top of the shock engine.

Everything here is additive: the base engine in ``engine.py`` is untouched,
so the published base case (Apple, -20%, five suppliers, about $3.0B of
first-year revenue) is unchanged.  Three tools are provided:

* ``sensitivity``       -- total damage as the size of the cut varies.
* ``monte_carlo``       -- percentile bands when the cut, the pass-through
                           of a cut to suppliers, inventory behaviour and
                           cost responses are all uncertain.
* ``systemic_ranking``  -- which customers the network leans on most, ranked
                           by a standardised shock, plus a Leontief
                           (all-paths) influence score; and which suppliers
                           are most concentrated on a single customer.

``web/advanced.js`` is a port of this module.  The Monte Carlo uses a small
seeded PRNG (mulberry32 + Box-Muller) implemented identically in both
languages, so Python and the browser draw the same sequence and
``tests/test_advanced.py`` can hold them to parity.
"""
from __future__ import annotations

import math
from dataclasses import replace

import numpy as np

from .engine import Network, Params, Shock, run

# --------------------------------------------------------------------------
# Seeded PRNG, identical in web/advanced.js
# --------------------------------------------------------------------------

_MASK = 0xFFFFFFFF


class Rng:
    """mulberry32 uniform draws + Box-Muller normals (with a spare)."""

    def __init__(self, seed: int = 7):
        self.state = seed & _MASK
        self._spare: float | None = None

    def uniform(self) -> float:
        self.state = (self.state + 0x6D2B79F5) & _MASK
        t = self.state
        t = ((t ^ (t >> 15)) * (t | 1)) & _MASK
        t ^= (t + (((t ^ (t >> 7)) * (t | 61)) & _MASK)) & _MASK
        return ((t ^ (t >> 14)) & _MASK) / 4294967296.0

    def normal(self, mu: float = 0.0, sd: float = 1.0) -> float:
        if sd == 0:
            return mu
        if self._spare is not None:
            z, self._spare = self._spare, None
            return mu + sd * z
        u = max(self.uniform(), 1e-12)
        v = self.uniform()
        r = math.sqrt(-2.0 * math.log(u))
        self._spare = r * math.sin(2.0 * math.pi * v)
        return mu + sd * r * math.cos(2.0 * math.pi * v)


def _clip(x: float, lo: float, hi: float) -> float:
    return min(hi, max(lo, x))


def _totals(result: dict[str, dict], exclude: set[str]) -> dict:
    rows = [r for k, r in result.items() if k not in exclude]
    return {
        "revenue_change": float(sum(r["revenue_change"] for r in rows)),
        "ebit_change": float(sum(r["ebit_change"] for r in rows)),
        "cash_change": float(sum(r["cash_change"] for r in rows)),
        "suppliers_hit": int(sum(1 for r in rows if r["revenue_change"] < -5e4)),
    }


def _orders_customers(shocks: list[Shock]) -> set[str]:
    # A company that cuts orders by choice is not counted as a victim,
    # matching the website's headline.
    return {s.company for s in shocks if s.kind == "orders"}


# --------------------------------------------------------------------------
# Sensitivity: damage as a function of cut size
# --------------------------------------------------------------------------

def sensitivity(net: Network, fins: dict[str, dict], shocks: list[Shock],
                p: Params = Params(), cuts=(0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 0.40),
                horizon: int = 4) -> list[dict]:
    """Re-run the scenario with every shock rescaled to each cut in ``cuts``.

    ``cuts`` are positive fractions (0.20 = a 20% cut).  Shock kinds and
    durations are preserved; only the size changes, so multi-customer
    scenarios sweep all customers together.
    """
    exclude = _orders_customers(shocks)
    out = []
    for cut in cuts:
        scaled = [replace(s, size=-abs(cut) if s.size < 0 else abs(cut)) for s in shocks]
        result = run(net, fins, scaled, p, horizon)
        out.append({"cut": float(cut), **_totals(result, exclude)})
    return out


# --------------------------------------------------------------------------
# Monte Carlo percentile bands
# --------------------------------------------------------------------------

def monte_carlo(net: Network, fins: dict[str, dict], shocks: list[Shock],
                p: Params = Params(), draws: int = 1000, seed: int = 7,
                cut_sd: float = 0.20, pass_through_sd: float = 0.09,
                theta_sd: float = 0.02, beta_sd: float = 0.10,
                horizon: int = 4) -> dict:
    """Percentile bands under parameter uncertainty.

    Per draw, independently:
    * each shock size is scaled by ``Normal(1, cut_sd)`` (clipped at 0);
    * every revenue share is scaled by ``Normal(1, pass_through_sd)`` --
      how fully a customer's cut reaches its suppliers.  The default 0.09
      comes from the backtest: the pass-through slope's 90% range implies a
      relative standard deviation of about that size.  Rows are rescaled
      back under 100% if needed, as in ``graph.build``;
    * ``theta`` (inventory adjustment speed) jitters by ``theta_sd``;
    * each company's cost elasticities jitter by ``beta_sd``.

    With every ``*_sd`` at zero the result collapses exactly onto the base
    engine run.  The same seed always gives the same bands.
    """
    if draws < 1:
        raise ValueError("draws must be at least 1")
    rng = Rng(seed)
    exclude = _orders_customers(shocks)
    keys = sorted(fins)
    rev = {k: np.empty(draws) for k in keys}
    ebit = {k: np.empty(draws) for k in keys}
    tot_rev, tot_ebit, tot_cash = (np.empty(draws) for _ in range(3))

    for d in range(draws):
        scale = max(0.0, rng.normal(1.0, pass_through_sd))
        W = net.W * scale
        over = np.maximum(W.sum(axis=1), 1.0)
        W = W / over[:, None]
        draw_net = Network(net.ids, W, net.inv_quarters)
        draw_shocks = [replace(s, size=s.size * max(0.0, rng.normal(1.0, cut_sd)))
                       for s in shocks]
        draw_p = replace(p, theta=_clip(rng.normal(p.theta, theta_sd), 0.0, 1.0))
        draw_fins = {}
        for k in keys:  # sorted: draw order must match web/advanced.js
            f = dict(fins[k])
            f["cogs_beta"] = _clip(rng.normal(f["cogs_beta"], beta_sd), 0.0, 1.2)
            f["opex_beta"] = _clip(rng.normal(f["opex_beta"], beta_sd), 0.0, 1.0)
            draw_fins[k] = f
        result = run(draw_net, draw_fins, draw_shocks, draw_p, horizon)
        t = _totals(result, exclude)
        tot_rev[d], tot_ebit[d], tot_cash[d] = (t["revenue_change"], t["ebit_change"],
                                                t["cash_change"])
        for k in keys:
            rev[k][d] = result[k]["revenue_change"]
            ebit[k][d] = result[k]["ebit_change"]

    def band(a: np.ndarray) -> dict:
        q = np.percentile(a, [5, 25, 50, 75, 95])
        return {"p5": float(q[0]), "p25": float(q[1]), "p50": float(q[2]),
                "p75": float(q[3]), "p95": float(q[4]), "mean": float(a.mean())}

    return {
        "draws": draws, "seed": seed,
        "assumptions": {"cut_sd": cut_sd, "pass_through_sd": pass_through_sd,
                        "theta_sd": theta_sd, "beta_sd": beta_sd},
        "total": {"revenue_change": band(tot_rev), "ebit_change": band(tot_ebit),
                  "cash_change": band(tot_cash)},
        "companies": {k: {"revenue_change": band(rev[k]), "ebit_change": band(ebit[k])}
                      for k in keys},
    }


# --------------------------------------------------------------------------
# Systemic ranking: who the network leans on
# --------------------------------------------------------------------------

def leontief(net: Network) -> np.ndarray:
    """All-paths influence: L[s, c] = total sales sensitivity of s to c.

    If orders move one-for-one with sales, sales deviations satisfy
    ``ds = W ds + shock``, so ``ds = (I - W)^-1 shock``.  Column c of the
    inverse sums every direct and indirect path from c to each supplier.
    """
    n = len(net.ids)
    try:
        return np.linalg.solve(np.eye(n) - net.W, np.eye(n))
    except np.linalg.LinAlgError:
        # I - W is singular exactly when a closed loop of firms names
        # each other for 100% of revenue: influence circulates for ever
        # and the all-paths total is infinite, not a number.  Say that
        # instead of handing callers a raw linear-algebra error.
        raise ValueError(
            "the Leontief inverse does not exist for this network: "
            "a closed loop of firms whose named shares sum to 100% "
            "makes all-paths influence unbounded") from None


def systemic_ranking(net: Network, fins: dict[str, dict], cut: float = 0.20,
                     p: Params = Params(), horizon: int = 4) -> dict:
    """Rank customers by the damage of a standardised order cut.

    For every company that at least one supplier names as a customer, run
    the full engine with a ``cut`` order shock and total the supplier
    damage.  Also reports the Leontief dollar influence (revenue-weighted
    all-paths sensitivity) and damage concentration (Herfindahl index of
    the loss shares: 1 means one supplier takes everything).

    ``suppliers`` ranks concentration risk the other way: each supplier's
    largest-customer share and customer HHI.
    """
    L = leontief(net)
    revenue = np.array([fins[k]["revenue"] if k in fins else 0.0 for k in net.ids])
    customers = sorted({net.ids[c] for c in range(len(net.ids)) if net.W[:, c].any()})
    rows = []
    for c in customers:
        result = run(net, fins, [Shock(c, -abs(cut))], p, horizon)
        losses = np.array([max(0.0, -result[k]["revenue_change"]) if k in result else 0.0
                           for k in net.ids])
        total = float(losses.sum())
        shares = losses / total if total > 0 else losses
        j = net.index[c]
        rows.append({
            "customer": c,
            "revenue_at_risk": float((net.W[:, j] * revenue).sum()),
            "revenue_change": -total,
            "ebit_change": float(sum(r["ebit_change"] for k, r in result.items() if k != c)),
            "suppliers_hit": int((losses > 5e4).sum()),
            "damage_hhi": float((shares ** 2).sum()),
            "leontief_influence": float((L[:, j] * revenue).sum() - revenue[j]),
        })
    rows.sort(key=lambda r: r["revenue_change"])

    suppliers = []
    for s, k in enumerate(net.ids):
        if k not in fins or not net.W[s].any():
            continue
        j = int(np.argmax(net.W[s]))
        suppliers.append({
            "supplier": k,
            "largest_customer": net.ids[j],
            "largest_share": float(net.W[s, j]),
            "customer_hhi": float((net.W[s] ** 2).sum()),
            "named_share": float(net.W[s].sum()),
        })
    suppliers.sort(key=lambda r: -r["customer_hhi"])
    return {"cut": float(cut), "customers": rows, "suppliers": suppliers}
