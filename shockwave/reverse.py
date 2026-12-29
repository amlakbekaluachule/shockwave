"""Reverse stress testing: from a loss target back to the shock.

The forward tools answer "this customer cuts 20% -- what breaks?".
A reverse stress test asks the question a risk committee actually
poses: "what would have to happen for us to lose $5B of supplier
revenue?"  :func:`reverse_stress` takes one shocked company (the
template shock's company, kind and duration) and a target total
revenue change, and solves for the cut size that produces it, by
bisection on the engine itself -- every trial is a full forward run,
so the answer inherits the model's inventory and second-round
behaviour exactly, curvature included.

Damage in this engine is monotone in the cut size (a bigger cut never
helps a supplier; the sensitivity sweep in ``advanced.py`` shows the
near-proportional shape), and the solver checks that invariant on
every bracket it keeps: if a trial lands outside the bracket's damage
range it raises rather than return a number built on a false premise.

The totals follow the headline convention of the rest of the project:
a company that cuts its own orders by choice is not counted among its
own victims.  If the target loss is larger than even a 100% cut can
produce, the result says so plainly -- ``reachable`` is False, and the
reported cut and achieved damage are those at ``max_cut``, the worst
the model can do to that company's suppliers.
"""
from __future__ import annotations

from dataclasses import replace

from .advanced import _orders_customers, _totals
from .engine import Network, Params, Shock, run


def reverse_stress(net: Network, fins: dict[str, dict], template: Shock,
                   target_revenue_change: float, p: Params = Params(),
                   horizon: int = 4, max_cut: float = 1.0,
                   tol_change: float = 1e5, tol_cut: float = 1e-7,
                   max_evals: int = 200) -> dict:
    """Solve for the cut on ``template.company`` hitting a revenue target.

    ``target_revenue_change`` is a dollar change in total supplier
    revenue over the horizon, stated the way the engine states it:
    negative is a loss (``-5e9`` is a $5B loss).  The template's size
    is ignored; its company, kind and duration are kept, and the
    solved shock is a cut (negative size) between 0 and ``max_cut``.

    Bisection stops when a trial lands within ``tol_change`` dollars
    of the target or the bracket is narrower than ``tol_cut``.
    ``evaluations`` counts the forward runs used.
    """
    if template.company not in net.index:
        raise ValueError(f"{template.company!r} is not in this network")
    if target_revenue_change > 0:
        raise ValueError("target_revenue_change must be a loss (<= 0); "
                         "a cut cannot add supplier revenue")
    if not 0.0 < max_cut <= 1.0:
        raise ValueError("max_cut must lie in (0, 1]")

    exclude = _orders_customers([template])
    evals = 0

    def damage(cut: float) -> tuple[float, dict]:
        nonlocal evals
        evals += 1
        shock = replace(template, size=-cut)
        t = _totals(run(net, fins, [shock], p, horizon), exclude)
        return t["revenue_change"], t

    if target_revenue_change == 0.0:
        achieved, totals = damage(0.0)
        return _result(template, target_revenue_change, achieved, 0.0,
                       True, evals, totals)

    worst, worst_totals = damage(max_cut)
    if target_revenue_change < worst:
        # Even the largest allowed cut cannot lose this much.
        return _result(template, target_revenue_change, worst, max_cut,
                       False, evals, worst_totals)

    lo, hi = 0.0, max_cut            # damage(lo) = 0 >= target >= damage(hi)
    d_lo, d_hi = 0.0, worst
    best_cut, best_totals, best_d = max_cut, worst_totals, worst
    while evals < max_evals:
        mid = 0.5 * (lo + hi)
        d_mid, t_mid = damage(mid)
        if not d_hi - 1e-6 <= d_mid <= d_lo + 1e-6:
            raise ValueError(
                "total damage is not monotone in the cut size "
                f"(cut {mid:.4f} gave {d_mid:,.0f}, outside the bracket "
                f"[{d_hi:,.0f}, {d_lo:,.0f}]); bisection does not apply")
        if abs(d_mid - target_revenue_change) < abs(best_d - target_revenue_change):
            best_cut, best_totals, best_d = mid, t_mid, d_mid
        if abs(d_mid - target_revenue_change) <= tol_change or hi - lo <= tol_cut:
            break
        if d_mid > target_revenue_change:
            lo, d_lo = mid, d_mid
        else:
            hi, d_hi = mid, d_mid
    return _result(template, target_revenue_change, best_d, best_cut,
                   True, evals, best_totals)


def _result(template: Shock, target: float, achieved: float, cut: float,
            reachable: bool, evals: int, totals: dict) -> dict:
    return {
        "company": template.company,
        "kind": template.kind,
        "target_revenue_change": float(target),
        "achieved_revenue_change": float(achieved),
        "cut": float(cut),
        "shock_size": float(-cut),
        "reachable": bool(reachable),
        "evaluations": evals,
        "ebit_change": totals["ebit_change"],
        "cash_change": totals["cash_change"],
        "suppliers_hit": totals["suppliers_hit"],
    }
