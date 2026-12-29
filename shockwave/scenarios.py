"""Scenario engine: joint shocks, correlated Monte Carlo, tail risk.

Three upgrades over the single-customer tools in ``advanced.py``, all
additive -- the base engine and the published base case are untouched.

* **Joint shocks.**  Two (or more) customers cut at once.  ``joint``
  runs the combination and each customer alone, and reports the
  *interaction*: joint damage minus the sum of the standalone damages.
  The interaction is not zero because the engine is not linear in the
  shocks -- a supplier hit by both customers draws down the same
  inventory and the same cost base twice, and second-round paths from
  the two shocks run into each other.  Its sign is an empirical
  question the module answers per scenario rather than assumes.

* **Correlated Monte Carlo.**  ``advanced.monte_carlo`` jitters each
  shock size independently.  Real cuts are not independent: when one
  cloud giant trims capex, the others usually do too.  ``correlated``
  draws the shock-size multipliers from a Gaussian copula -- standard
  normal margins joined by a correlation matrix, generated through its
  Cholesky factor -- so a single ``rho`` (or a full matrix) ties the
  customers' fortunes together.  Everything else follows the same
  recipe and the same seeded PRNG as ``advanced.monte_carlo``, so a
  seed fully determines the run, in the tests and in production.

* **Tail metrics.**  Percentile bands describe the middle of the
  distribution; risk lives in the tail.  ``tail_metrics`` reports
  value-at-risk and expected shortfall of the total revenue *loss*
  (stated as a positive number) at 95% and 99%: the loss that is
  exceeded with probability 5% (1%), and the average loss given that
  it is exceeded.  Expected shortfall is the more honest of the two --
  it sees how bad the bad draws are, not just where they start.
"""
from __future__ import annotations

from dataclasses import replace

import numpy as np

from .advanced import Rng, _clip, _orders_customers, _totals
from .engine import Network, Params, Shock, run


# --------------------------------------------------------------------------
# Joint shocks and the interaction term
# --------------------------------------------------------------------------

def joint(net: Network, fins: dict[str, dict], shocks: list[Shock],
          p: Params = Params(), horizon: int = 4) -> dict:
    """Run shocks together and separately; report the interaction.

    ``standalone`` maps each shocked customer to the totals its shock
    produces alone (with that customer excluded from its own victim
    list, as in the headline).  ``interaction`` is what the combination
    adds beyond the sum of the parts, for revenue and operating
    profit, in dollars.
    """
    if len(shocks) < 2:
        raise ValueError("a joint shock needs at least two shocks; "
                         "use engine.run for a single customer")
    companies = [s.company for s in shocks]
    if len(set(companies)) != len(companies):
        # The standalone table is keyed by company, so a repeated
        # company would be counted once in the sum of the parts while
        # the engine merges the duplicates (largest cut wins) -- the
        # "interaction" would be an artefact of the bookkeeping, not
        # of the model.  One shock per company is the joint question.
        raise ValueError("a joint shock needs one shock per company; "
                         f"got {companies}")
    combined = run(net, fins, shocks, p, horizon)
    out = {"total": _totals(combined, _orders_customers(shocks)),
           "companies": combined, "standalone": {}, "interaction": {}}
    sum_rev = sum_ebit = 0.0
    for sh in shocks:
        solo = run(net, fins, [sh], p, horizon)
        t = _totals(solo, {sh.company} if sh.kind == "orders" else set())
        out["standalone"][sh.company] = t
        sum_rev += t["revenue_change"]
        sum_ebit += t["ebit_change"]
    out["interaction"] = {
        "revenue_change": out["total"]["revenue_change"] - sum_rev,
        "ebit_change": out["total"]["ebit_change"] - sum_ebit,
    }
    return out


# --------------------------------------------------------------------------
# Tail metrics
# --------------------------------------------------------------------------

def tail_metrics(losses: np.ndarray | list[float]) -> dict:
    """VaR and expected shortfall of a loss sample, at 95% and 99%.

    ``losses`` are positive numbers (dollars lost).  VaR at level a is
    the a-quantile of the sample (linear interpolation, as in
    ``numpy.percentile``); expected shortfall is the mean of the
    sample values at or beyond that quantile -- with a finite sample
    this is the tail-conditional mean over the worst
    ``(1 - a)`` fraction of draws, up to ties at the quantile.
    """
    a = np.sort(np.asarray(losses, float))
    if a.size == 0:
        raise ValueError("no draws")
    if not np.isfinite(a).all():
        raise ValueError("losses must be finite; a NaN draw would "
                         "silently poison every tail figure")
    out: dict[str, float] = {}
    for level in (0.95, 0.99):
        var = float(np.percentile(a, level * 100))
        tail = a[a >= var]
        out[f"var{int(level * 100)}"] = var
        out[f"es{int(level * 100)}"] = float(tail.mean()) if tail.size else var
    out["mean"] = float(a.mean())
    out["max"] = float(a[-1])
    return out


# --------------------------------------------------------------------------
# Correlated Monte Carlo (Gaussian copula over the shock sizes)
# --------------------------------------------------------------------------

def cholesky(corr: np.ndarray) -> np.ndarray:
    """Lower Cholesky factor of a correlation matrix, with validation."""
    C = np.asarray(corr, float)
    if C.ndim != 2 or C.shape[0] != C.shape[1]:
        raise ValueError("correlation matrix must be square")
    if not np.allclose(C, C.T, atol=1e-12):
        raise ValueError("correlation matrix must be symmetric")
    if not np.allclose(np.diag(C), 1.0, atol=1e-12):
        raise ValueError("correlation matrix must have unit diagonal")
    try:
        return np.linalg.cholesky(C)
    except np.linalg.LinAlgError:
        raise ValueError("correlation matrix is not positive definite") from None


def correlated_normals(rng: Rng, corr: np.ndarray, draws: int) -> np.ndarray:
    """``draws`` x k matrix of standard normals with correlation ``corr``.

    Draw order is fixed -- draw by draw, component by component -- so a
    seed reproduces the matrix exactly, which the tests rely on.
    """
    L = cholesky(corr)
    k = L.shape[0]
    z = np.empty((draws, k))
    for d in range(draws):
        indep = np.array([rng.normal() for _ in range(k)])
        z[d] = L @ indep
    return z


def equicorrelation(k: int, rho: float) -> np.ndarray:
    """k x k correlation matrix with every off-diagonal equal to ``rho``."""
    if not -1.0 / max(k - 1, 1) < rho < 1.0:
        raise ValueError("rho out of range for an equicorrelation matrix")
    C = np.full((k, k), rho)
    np.fill_diagonal(C, 1.0)
    return C


def correlated_monte_carlo(net: Network, fins: dict[str, dict],
                           shocks: list[Shock], p: Params = Params(),
                           draws: int = 1000, seed: int = 7,
                           rho: float | np.ndarray = 0.5,
                           cut_sd: float = 0.20,
                           pass_through_sd: float = 0.09,
                           theta_sd: float = 0.02, beta_sd: float = 0.10,
                           horizon: int = 4) -> dict:
    """Monte Carlo with the shock sizes tied by a Gaussian copula.

    Per draw, the vector of shock-size multipliers is
    ``max(0, 1 + cut_sd * z)`` with ``z`` jointly normal with the given
    correlation across the shocked customers (``rho`` may be a scalar,
    read as equicorrelation, or a full matrix in shock order).  The
    remaining uncertainties -- pass-through, inventory speed, cost
    elasticities -- are drawn exactly as in ``advanced.monte_carlo``,
    after the copula draws, so the two functions stay comparable and
    ``rho = 0`` recovers independent shock sizes (though not the same
    random sequence: the copula consumes its normals first).

    Returns percentile bands like ``monte_carlo``, plus the raw total
    revenue change per draw, the shock multipliers actually used, and
    tail metrics on the loss.
    """
    if draws < 1:
        raise ValueError("draws must be at least 1")
    if len(shocks) < 1:
        raise ValueError("at least one shock is required")
    corr = (equicorrelation(len(shocks), float(rho)) if np.isscalar(rho)
            else np.asarray(rho, float))
    if corr.shape != (len(shocks), len(shocks)):
        raise ValueError(
            "correlation matrix must have one row and column per shock "
            f"({len(shocks)} shocks, got shape {corr.shape})")
    rng = Rng(seed)
    z = correlated_normals(rng, corr, draws)
    multipliers = np.maximum(0.0, 1.0 + cut_sd * z)

    exclude = _orders_customers(shocks)
    keys = sorted(fins)
    tot_rev = np.empty(draws)
    tot_ebit = np.empty(draws)
    for d in range(draws):
        scale = max(0.0, rng.normal(1.0, pass_through_sd))
        W = net.W * scale
        over = np.maximum(W.sum(axis=1), 1.0)
        W = W / over[:, None]
        draw_net = Network(net.ids, W, net.inv_quarters)
        draw_shocks = [replace(s, size=s.size * float(multipliers[d, j]))
                       for j, s in enumerate(shocks)]
        draw_p = replace(p, theta=_clip(rng.normal(p.theta, theta_sd), 0.0, 1.0))
        draw_fins = {}
        for k in keys:
            f = dict(fins[k])
            f["cogs_beta"] = _clip(rng.normal(f["cogs_beta"], beta_sd), 0.0, 1.2)
            f["opex_beta"] = _clip(rng.normal(f["opex_beta"], beta_sd), 0.0, 1.0)
            draw_fins[k] = f
        t = _totals(run(draw_net, draw_fins, draw_shocks, draw_p, horizon), exclude)
        tot_rev[d], tot_ebit[d] = t["revenue_change"], t["ebit_change"]

    def band(a: np.ndarray) -> dict:
        q = np.percentile(a, [5, 25, 50, 75, 95])
        return {"p5": float(q[0]), "p25": float(q[1]), "p50": float(q[2]),
                "p75": float(q[3]), "p95": float(q[4]), "mean": float(a.mean())}

    return {
        "draws": draws, "seed": seed,
        "correlation": corr.tolist(),
        "assumptions": {"cut_sd": cut_sd, "pass_through_sd": pass_through_sd,
                        "theta_sd": theta_sd, "beta_sd": beta_sd},
        "total": {"revenue_change": band(tot_rev), "ebit_change": band(tot_ebit)},
        "tail": {"revenue_loss": tail_metrics(-tot_rev),
                 "ebit_loss": tail_metrics(-tot_ebit)},
        "draws_revenue_change": [float(v) for v in tot_rev],
        "shock_multipliers": multipliers.tolist(),
    }


def copula_summary(z: np.ndarray) -> dict:
    """Empirical correlation of a drawn normal matrix (for diagnostics)."""
    if z.shape[0] < 2 or z.shape[1] < 2:
        return {"correlation": [[1.0]]}
    C = np.corrcoef(z, rowvar=False)
    return {"correlation": [[float(v) for v in row] for row in np.atleast_2d(C)]}


def joint_tail_report(net: Network, fins: dict[str, dict], shocks: list[Shock],
                      p: Params = Params(), draws: int = 500, seed: int = 7,
                      rho: float = 0.5) -> dict:
    """One-call summary: joint point estimate + correlated tail risk.

    This is the number a risk committee actually asks for: the joint
    scenario's deterministic outcome, and how bad the same scenario
    gets in the tail when the customers' cuts move together.
    """
    point = joint(net, fins, shocks, p)
    mc = correlated_monte_carlo(net, fins, shocks, p, draws=draws,
                                seed=seed, rho=rho)
    return {
        "point_estimate": {"revenue_change": point["total"]["revenue_change"],
                           "ebit_change": point["total"]["ebit_change"],
                           "interaction": point["interaction"]},
        "median": mc["total"]["revenue_change"]["p50"],
        "tail": mc["tail"],
        "draws": draws, "seed": seed, "rho": rho,
    }
