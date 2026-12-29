"""Bootstrap confidence intervals for supplier impacts.

``advanced.monte_carlo`` already jitters the uncertain parameters and
reports percentile bands for the *totals*.  This module answers the
per-supplier version of the question -- "Qualcomm loses $1.767B; how
sure are we?" -- with three deliberate differences:

* **The point estimate is the deterministic run.**  It is computed
  once, with no jitter, and reported alongside the interval, so for
  the published scenario it is the locked base case to the dollar --
  not the median of the draws, which would quietly move the headline.
* **The interval is at a stated level.**  ``level=0.90`` gives the
  5th--95th percentile band of the resampled impacts; ``level=0.95``
  gives 2.5th--97.5th.  The level is in the output, not implied.
* **Only the top suppliers are reported** (``top_n`` by absolute
  point-estimate revenue impact), each with its revenue and profit
  intervals, because a committee reads the firms that matter.

The resampling is parametric, over the same documented distributions
as ``advanced.monte_carlo``, drawn in the same order from the same
seeded PRNG, so the two tools agree draw for draw and a seed fully
determines the result:

* each shock size is scaled by ``Normal(1, cut_sd)``, clipped at 0 --
  how deep the customer's cut really is;
* every revenue share is scaled by ``Normal(1, pass_through_sd)`` --
  how fully a cut reaches suppliers (the default 0.09 is the
  backtest's pass-through slope spread, as in ``monte_carlo``);
* ``theta`` jitters by ``theta_sd``; each firm's cost elasticities
  jitter by ``beta_sd``, clipped to their documented ranges.

These are *parameter* intervals: they cover doubt about the model's
inputs, not about the filings themselves, and not the chance that a
customer spares one supplier while ending another's contract.  With
every ``*_sd`` at zero the intervals collapse exactly onto the point
estimate -- a property the tests use.
"""
from __future__ import annotations

from dataclasses import replace

import numpy as np

from .advanced import Rng, _clip, _orders_customers, _totals
from .engine import Network, Params, Shock, run


def _interval(values: np.ndarray, point: float, level: float) -> dict:
    tail = (1.0 - level) / 2.0 * 100.0
    lo, hi = np.percentile(values, [tail, 100.0 - tail])
    return {"point": float(point), "lo": float(lo), "hi": float(hi),
            "mean": float(values.mean())}


def bootstrap_ci(net: Network, fins: dict[str, dict], shocks: list[Shock],
                 p: Params = Params(), draws: int = 1000, seed: int = 7,
                 level: float = 0.90, top_n: int = 5,
                 cut_sd: float = 0.20, pass_through_sd: float = 0.09,
                 theta_sd: float = 0.02, beta_sd: float = 0.10,
                 horizon: int = 4) -> dict:
    """Percentile CIs for the top suppliers' revenue and profit impacts.

    Returns the deterministic point estimate (totals and per firm),
    the resampled interval for the totals, and one row per top
    supplier with its intervals.  Rows are sorted by the absolute
    point-estimate revenue change, largest first.
    """
    if draws < 1:
        raise ValueError("draws must be at least 1")
    if not 0.0 < level < 1.0:
        raise ValueError("level must lie in (0, 1)")
    if top_n < 1:
        raise ValueError("top_n must be at least 1")

    point_run = run(net, fins, shocks, p, horizon)
    point_totals = _totals(point_run, _orders_customers(shocks))

    rng = Rng(seed)
    keys = sorted(fins)
    rev = {k: np.empty(draws) for k in keys}
    ebit = {k: np.empty(draws) for k in keys}
    tot_rev, tot_ebit = np.empty(draws), np.empty(draws)
    exclude = _orders_customers(shocks)
    for d in range(draws):
        # Same recipe, same order as advanced.monte_carlo.
        scale = max(0.0, rng.normal(1.0, pass_through_sd))
        W = net.W * scale
        over = np.maximum(W.sum(axis=1), 1.0)
        W = W / over[:, None]
        draw_net = Network(net.ids, W, net.inv_quarters)
        draw_shocks = [replace(s, size=s.size * max(0.0, rng.normal(1.0, cut_sd)))
                       for s in shocks]
        draw_p = replace(p, theta=_clip(rng.normal(p.theta, theta_sd), 0.0, 1.0))
        draw_fins = {}
        for k in keys:
            f = dict(fins[k])
            f["cogs_beta"] = _clip(rng.normal(f["cogs_beta"], beta_sd), 0.0, 1.2)
            f["opex_beta"] = _clip(rng.normal(f["opex_beta"], beta_sd), 0.0, 1.0)
            draw_fins[k] = f
        result = run(draw_net, draw_fins, draw_shocks, draw_p, horizon)
        t = _totals(result, exclude)
        tot_rev[d], tot_ebit[d] = t["revenue_change"], t["ebit_change"]
        for k in keys:
            rev[k][d] = result[k]["revenue_change"]
            ebit[k][d] = result[k]["ebit_change"]

    ranked = sorted(keys, key=lambda k: -abs(point_run[k]["revenue_change"]))
    companies = [{
        "ticker": k,
        "revenue_change": _interval(rev[k], point_run[k]["revenue_change"],
                                    level),
        "ebit_change": _interval(ebit[k], point_run[k]["ebit_change"], level),
    } for k in ranked[:top_n]]

    return {
        "draws": draws, "seed": seed, "level": level,
        "assumptions": {"cut_sd": cut_sd, "pass_through_sd": pass_through_sd,
                        "theta_sd": theta_sd, "beta_sd": beta_sd},
        "point_estimate": {"revenue_change": point_totals["revenue_change"],
                           "ebit_change": point_totals["ebit_change"],
                           "cash_change": point_totals["cash_change"],
                           "suppliers_hit": point_totals["suppliers_hit"]},
        "total": {
            "revenue_change": _interval(tot_rev, point_totals["revenue_change"],
                                        level),
            "ebit_change": _interval(tot_ebit, point_totals["ebit_change"],
                                     level),
        },
        "companies": companies,
    }
