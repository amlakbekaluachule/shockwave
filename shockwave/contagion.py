"""Multi-round contagion over the supplier graph.

The base engine (``engine.py``) answers the published question -- who loses
what in the first year when a customer cuts orders -- with a quarterly
stock-and-flow model.  This module answers a different, deliberately
simpler question in a separate place, so the two are never confused:

    If a customer's orders fall by a fixed fraction and stay there, how
    does the *sales* deviation spread, round by round, from direct
    suppliers to suppliers of suppliers and beyond?

The algebra is the textbook input-output one.  Write ``W[s, c]`` for the
share of supplier ``s``'s revenue that comes from customer ``c`` (the same
matrix the engine uses) and ``x`` for the vector of sales deviations, as
fractions of each firm's normal sales.  A firm's orders deviation is
assumed to equal its sales deviation -- it buys in proportion to what it
sells -- except for the firms the scenario shocks directly, whose orders
deviation is imposed from outside.  Then

    round 1:   x1 = W u                       (direct suppliers only)
    round k:   xk = a * W M x(k-1)            (k >= 2)
    total:     x  = x1 + x2 + ...  =  (I - a W M)^-1 W u

where ``u`` is the imposed orders-deviation vector, ``M`` zeroes the
shocked firms (their orders are imposed, not modelled), and ``a`` is a
damping factor in [0, 1]: ``a = 1`` passes every sales loss on as an
equal orders loss, ``a < 1`` says firms absorb part of a sales loss
(cancelling discretionary spend, drawing down cash) before cutting
orders.  Damping also guarantees convergence: row sums of ``W`` are at
most 1, so the spectral radius of ``a W M`` is at most ``a < 1``.

What this is *not*: it is a steady-state, linear pass-through of *named*
filing links only.  It does not reconstruct any firm's true dependency
graph -- links below the SEC naming threshold are missing, so every
round here is a lower bound on the real web of exposure -- and it has no
inventory dynamics, no timing and no prices.  The engine's quarterly
model remains the source of the headline numbers; this module exists to
show *how much of the damage is second-order and beyond*, which the
headline's direct/indirect split only summarises.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .engine import Network, Shock


@dataclass
class Propagation:
    """Round-by-round sales deviations for one imposed orders shock.

    ``rounds[r]`` is the sales-deviation vector (fractions of normal
    sales) contributed by round ``r + 1``; round 1 is the direct effect
    on the shocked customers' own suppliers.  ``total`` is the sum over
    rounds, and ``closed_form`` is the same total computed by solving
    the linear system directly -- the two must agree, and the tests hold
    them to it.
    """
    rounds: np.ndarray          # [round, firm] sales deviations
    total: np.ndarray           # [firm] summed over rounds
    closed_form: np.ndarray     # [firm] from (I - a W M)^-1 W u
    shocked: list[str]          # firms whose orders were imposed
    damping: float

    @property
    def n_rounds(self) -> int:
        return len(self.rounds)

    def round_totals(self, revenue: np.ndarray | None = None) -> np.ndarray:
        """Deviation summed over firms per round, optionally in dollars.

        With ``revenue`` (annual revenue per firm, in the network's firm
        order) the result is the annualised revenue deviation per round:
        a deviation sustained for a year on a firm with revenue R is
        worth R * deviation dollars.
        """
        if revenue is None:
            return self.rounds.sum(axis=1)
        return self.rounds @ np.asarray(revenue, float)

    def second_order_share(self, revenue: np.ndarray | None = None) -> float:
        """Share of the total deviation that arrives after round 1."""
        t = self.round_totals(revenue)
        total = t.sum()
        return float(1.0 - t[0] / total) if total else 0.0


def _imposed(net: Network, shocks: list[Shock]) -> tuple[np.ndarray, list[str]]:
    """Orders-deviation vector u from a list of engine Shocks.

    Only ``kind="orders"`` shocks impose an orders path; a demand shock
    is a statement about a firm's own sales, which this module does not
    impose.  Repeated shocks to one firm take the largest cut, matching
    the engine's treatment of overlapping forced orders.
    """
    u = np.zeros(len(net.ids))
    hit: dict[int, float] = {}
    for sh in shocks:
        if sh.kind != "orders":
            raise ValueError(
                "contagion.impose takes orders shocks only; a demand shock "
                "sets a firm's own sales, which this module does not impose")
        i = net.index[sh.company]
        hit[i] = min(hit.get(i, 0.0), sh.size)
    for i, size in hit.items():
        u[i] = size
    return u, [net.ids[i] for i in sorted(hit)]


def propagate(net: Network, shocks: list[Shock], damping: float = 1.0,
              tol: float = 1e-12, max_rounds: int = 200) -> Propagation:
    """Iterate the contagion round by round until it dies out.

    Stops when a whole round moves no firm's sales by more than ``tol``
    (as a fraction of that firm's sales) or after ``max_rounds`` rounds.
    With ``damping = 1`` a perfectly closed loop of firms whose named
    shares sum to 100% would never die out; the filings network has no
    such loop, and the closed-form solve would fail loudly if one
    appeared, so the two methods cross-check each other.
    """
    if not 0.0 <= damping <= 1.0:
        raise ValueError("damping must lie in [0, 1]")
    if max_rounds < 1:
        raise ValueError(f"max_rounds must be at least 1, got {max_rounds!r}")
    if tol <= 0:
        raise ValueError(f"tol must be positive, got {tol!r}")
    u, shocked_names = _imposed(net, shocks)
    n = len(net.ids)
    mask = np.ones(n)
    mask[[net.index[k] for k in shocked_names]] = 0.0

    first = net.W @ u
    rounds = [first]
    step = first
    # With damping = 0 every later round is exactly zero, so the
    # iteration has died out by construction; without this case a
    # max_rounds of 1 reported "did not die out" for a shock that
    # provably goes nowhere after round 1.
    died_out = damping == 0.0
    for _ in range(max_rounds - 1):
        if died_out:
            break
        step = damping * (net.W @ (mask * step))
        if np.abs(step).max() < tol:
            died_out = True
            break
        rounds.append(step)
    if not died_out:
        # The iteration did not die out inside the round budget.  The
        # truncated total would silently disagree with the closed form,
        # so fail loudly instead -- the same contract as the engine's
        # "did not settle" error.
        raise RuntimeError(
            f"contagion did not die out within {max_rounds} rounds; "
            "raise max_rounds or lower the damping")
    rounds_arr = np.array(rounds)
    total = rounds_arr.sum(axis=0)

    # Closed form: x = W u + a W M x  =>  (I - a W M) x = W u.
    A = np.eye(n) - damping * (net.W * mask[None, :])
    closed = np.linalg.solve(A, first)
    return Propagation(rounds_arr, total, closed, shocked_names, damping)


def firm_rounds(prop: Propagation, net: Network, ticker: str) -> list[float]:
    """One firm's sales deviation, round by round (for display)."""
    return [float(v) for v in prop.rounds[:, net.index[ticker]]]


def dollar_impact(net: Network, fins: dict[str, dict], shocks: list[Shock],
                  damping: float = 1.0) -> dict:
    """Annualised dollar version of :func:`propagate`.

    Every firm's total sales deviation is multiplied by its annual
    revenue from the latest filings, as if the deviation were sustained
    for a full year.  Firms that appear in the network only as customers
    (no US filing, so no revenue on hand) contribute no dollars, only
    deviations.  The shocked firms themselves are excluded from the
    totals, matching the headline convention: a company that chooses to
    cut orders is not counted as its own victim.

    The result is reported next to, never instead of, the engine's
    numbers: ``direct_revenue_change`` is round 1 only, and
    ``indirect_revenue_change`` is everything after it.  For the
    published base case (Apple, -20%) the direct round here and the
    engine's first-year figure are close but not identical -- the engine
    adds inventory behaviour and a same-quarter lag on top of the same
    shares -- and the tests pin the engine's figure, not this one.
    """
    prop = propagate(net, shocks, damping)
    revenue = np.array([fins[k]["revenue"] if k in fins else 0.0 for k in net.ids])
    per_round = prop.round_totals(revenue)
    shocked = set(prop.shocked)
    keep = np.array([k not in shocked for k in net.ids])
    rows = []
    for i, k in enumerate(net.ids):
        if k not in fins or not keep[i] or abs(prop.total[i]) < 1e-9:
            continue
        rows.append({
            "ticker": k,
            "sales_deviation": float(prop.total[i]),
            "direct_deviation": float(prop.rounds[0][i]),
            "revenue_change": float(prop.total[i] * revenue[i]),
            "direct_revenue_change": float(prop.rounds[0][i] * revenue[i]),
            "rounds_to_90pct": _rounds_to(prop.rounds[:, i], 0.9),
        })
    rows.sort(key=lambda r: r["revenue_change"])
    rev_total = sum(r["revenue_change"] for r in rows)
    rev_direct = sum(r["direct_revenue_change"] for r in rows)
    return {
        "damping": damping,
        "shocked": prop.shocked,
        "rounds": int(prop.n_rounds),
        "per_round_revenue": [float(v) for v in per_round],
        "total_revenue_change": float(rev_total),
        "direct_revenue_change": float(rev_direct),
        "indirect_revenue_change": float(rev_total - rev_direct),
        # Firms can carry deviations but no dollars (zero revenue on
        # file); the share is then undefined, not an error.
        "second_order_share": float(1.0 - rev_direct / rev_total)
        if rev_total else 0.0,
        "companies": rows,
    }


def _rounds_to(round_devs: np.ndarray, frac: float) -> int:
    """First round by which ``frac`` of a firm's total deviation arrived."""
    total = round_devs.sum()
    if total == 0:
        return 0
    cum = np.cumsum(round_devs) / total
    return int(np.argmax(cum >= frac) + 1)


def tier_table(net: Network, prop: Propagation) -> list[dict]:
    """Group firms by the first round in which the shock reaches them.

    Tier 1 firms sell directly to a shocked customer; tier 2 firms sell
    to tier 1 firms, and so on.  A firm reached in several rounds is
    listed at its earliest tier.  This is the table behind the demo's
    propagation chart: it shows how far out the named-link web carries
    one customer's decision.
    """
    shocked = set(prop.shocked)
    first_seen: dict[str, int] = {}
    for r in range(prop.n_rounds):
        for i, k in enumerate(net.ids):
            if k not in shocked and k not in first_seen and abs(prop.rounds[r][i]) > 1e-12:
                first_seen[k] = r + 1
    tiers: dict[int, list[str]] = {}
    for k, t in first_seen.items():
        tiers.setdefault(t, []).append(k)
    return [{"tier": t, "firms": sorted(v),
             "sales_deviation": float(sum(prop.total[net.index[k]] for k in v))}
            for t, v in sorted(tiers.items())]
