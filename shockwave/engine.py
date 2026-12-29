"""The shock engine.

A quarterly stock-and-flow model. Everything is an index where 1.0 = the
company's normal quarter, and dollars are applied at the end.

    sales[s]   = unmapped share + sum over customers c of W[s, c] * orders[c]
    target[c]  = inventory_quarters[c] * sales[c]
    orders[c]  = sales[c] + theta * (target[c] - inventory[c])      (never < 0)
    inventory += orders - sales

The second and third lines allow a "bullwhip": a company that sells less also
needs less stock, so it may cut orders by more than its own sales fell. How much
is `theta`. It is estimated in calibrate.py, and in 15 years of chip-company
data it is small (about 0.05), so most damage here is direct, not amplified.

web/engine.js is a line-by-line port; tests/test_parity.py keeps them equal.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

# Interest-coverage bands to a synthetic credit rating (Damodaran, large firms).
RATING_BANDS = [
    (8.5, "AAA"), (6.5, "AA"), (5.5, "A+"), (4.25, "A"), (3.0, "A-"),
    (2.5, "BBB"), (2.25, "BB+"), (2.0, "BB"), (1.75, "B+"), (1.5, "B"),
    (1.25, "B-"), (0.8, "CCC"), (0.65, "CC"), (0.2, "C"), (-np.inf, "D"),
]


def rating_index(ebit: float, interest: float) -> int | None:
    """Position in RATING_BANDS, or None when there is no interest to cover."""
    if not interest or interest <= 0:
        return None
    coverage = ebit / interest
    return next(i for i, (floor, _) in enumerate(RATING_BANDS) if coverage >= floor)


@dataclass
class Params:
    theta: float = 0.05       # share of an inventory gap closed each quarter
    same_quarter: float = 0.9  # share of an order cut suppliers feel right away
    quarters: int = 8
    propagate: bool = True    # False = direct customers only (used as a baseline)

    def __post_init__(self):
        # Both rates are shares, so [0, 1] is their meaning, not a tuning
        # choice: theta = 1 is the CLI's "severe" stock dumping, and a
        # same_quarter above 1 would have suppliers feel more than the
        # whole cut in the quarter it lands.  Outside the range the
        # fixed-point loop still runs and returns plausible-looking
        # nonsense, so fail at construction instead.
        if not math.isfinite(self.theta) or not 0.0 <= self.theta <= 1.0:
            raise ValueError(f"theta must lie in [0, 1], got {self.theta!r}")
        if not math.isfinite(self.same_quarter) or not 0.0 <= self.same_quarter <= 1.0:
            raise ValueError(
                f"same_quarter must lie in [0, 1], got {self.same_quarter!r}")
        if self.quarters < 1:
            raise ValueError(f"quarters must be at least 1, got {self.quarters!r}")


@dataclass
class Shock:
    """`size` is a fraction: -0.20 means a 20% cut.

    kind="orders": the company cuts what it buys (its own sales are untouched).
    kind="demand": the company's own sales fall; its orders follow from the model.
    """
    company: str
    size: float
    kind: str = "orders"
    quarters: int = 4

    def __post_init__(self):
        if not math.isfinite(self.size):
            raise ValueError(f"shock size must be finite, got {self.size!r}")
        if self.kind not in ("orders", "demand"):
            raise ValueError(f"unknown shock kind {self.kind!r}")
        # A negative duration is not "no shock": simulate slices
        # [:stop] with stop < 0, which silently applies the shock to
        # all but the last |stop| quarters.  Zero is the honest no-op.
        if self.quarters < 0:
            raise ValueError(
                f"shock quarters must be at least 0, got {self.quarters!r}")


@dataclass
class Network:
    ids: list[str]
    W: np.ndarray                 # W[s, c] = share of s's revenue from c
    inv_quarters: np.ndarray      # quarters of cost held in inventory
    index: dict[str, int] = field(init=False)

    def __post_init__(self):
        self.index = {k: i for i, k in enumerate(self.ids)}
        self.W = np.asarray(self.W, float)
        self.inv_quarters = np.asarray(self.inv_quarters, float)
        n = len(self.ids)
        if len(self.index) != n:
            raise ValueError("company ids must be unique")
        if self.W.shape != (n, n):
            raise ValueError(
                f"W must be a square matrix over the {n} companies, "
                f"got shape {self.W.shape}")
        if self.inv_quarters.shape != (n,):
            raise ValueError(
                f"inv_quarters must have one entry per company ({n}), "
                f"got shape {self.inv_quarters.shape}")
        # NaN fails every comparison below (it is neither < 0 nor part
        # of a total > 1), so without a finiteness check one bad share
        # in the filings data would turn every result NaN instead of
        # failing here, where the bad input is.
        if not np.isfinite(self.W).all():
            raise ValueError("revenue shares must be finite")
        if not np.isfinite(self.inv_quarters).all():
            raise ValueError("inventory quarters must be finite")
        if (self.inv_quarters < 0).any():
            raise ValueError("inventory quarters cannot be negative")
        if (self.W < 0).any():
            raise ValueError("revenue shares cannot be negative")
        totals = self.W.sum(axis=1)
        if (totals > 1 + 1e-9).any():
            bad = [self.ids[i] for i in np.where(totals > 1 + 1e-9)[0]]
            raise ValueError(f"customers add up to more than 100% of revenue: {bad}")


@dataclass
class Paths:
    sales: np.ndarray      # [quarter, company] index
    orders: np.ndarray
    inventory: np.ndarray  # in quarters of normal sales
    felt: np.ndarray       # orders as suppliers experience them, after the lag


def simulate(net: Network, shocks: list[Shock], p: Params = Params()) -> Paths:
    n, T = len(net.ids), p.quarters
    unmapped = 1.0 - net.W.sum(axis=1)
    demand = np.ones((T, n))
    forced = np.full((T, n), np.nan)
    for sh in shocks:
        i, stop = net.index[sh.company], min(sh.quarters, T)
        level = max(0.0, 1.0 + sh.size)
        if sh.kind == "orders":
            # Overlapping orders shocks on one firm: the largest cut wins
            # in each quarter (the minimum forced level), which is what
            # contagion._imposed assumes of the engine.  Last-in-list
            # would make the result depend on shock ordering.
            cur = forced[:stop, i]
            forced[:stop, i] = np.where(np.isnan(cur), level,
                                        np.minimum(cur, level))
        elif sh.kind == "demand":
            demand[:stop, i] *= level
        else:
            raise ValueError(f"unknown shock kind {sh.kind!r}")

    sales, orders, inv = np.ones((T, n)), np.ones((T, n)), np.ones((T, n))
    felt_all = np.ones((T, n))
    prev_orders, prev_inv = np.ones(n), net.inv_quarters.copy()
    shocked = np.zeros(n, bool)
    shocked[[net.index[s.company] for s in shocks]] = True
    for t in range(T):
        o = prev_orders.copy()
        for _ in range(500):
            felt = p.same_quarter * o + (1 - p.same_quarter) * prev_orders
            if not p.propagate:
                felt = np.where(shocked, felt, 1.0)
            s = (unmapped + net.W @ felt) * demand[t]
            new = np.maximum(0.0, s + p.theta * (net.inv_quarters * s - prev_inv))
            hold = ~np.isnan(forced[t])
            # A company that chooses to cut orders is running its own plan, so
            # its stock level is not modelled while the cut lasts.
            new[hold] = forced[t][hold]
            done = np.abs(new - o).max() < 1e-12
            o = new
            if done:
                break
        else:
            raise RuntimeError("the network did not settle; check for a feedback loop")
        nxt = prev_inv + o - s
        nxt[hold] = prev_inv[hold]
        sales[t], orders[t], inv[t], felt_all[t] = s, o, nxt, felt
        prev_orders, prev_inv = o, nxt
    return Paths(sales, orders, inv, felt_all)


FIN_FIELDS = ("revenue", "cogs", "opex", "da", "interest", "cash", "debt",
              "receivables", "inventory", "payables")


def financials(fin: dict, sales: np.ndarray, orders: np.ndarray, inv: np.ndarray,
               inv_quarters: float, horizon: int = 4) -> dict:
    """Turn one company's index paths into dollars over `horizon` quarters.

    `fin` holds annual figures plus tax_rate and the two cost elasticities:
    cogs_beta = 0.8 means a 10% sales drop lowers cost of sales by 8%.
    """
    if horizon < 1:
        # h would be 0: the change sums are empty (zero) but the
        # working-capital lines read sales[h - 1] = sales[-1], the
        # *last* quarter, so cash would move on a zero-length horizon.
        raise ValueError(f"horizon must be at least 1 quarter, got {horizon!r}")
    f = {k: float(fin.get(k) or 0.0) for k in FIN_FIELDS}
    h = min(horizon, len(sales))
    ds, yrs = sales[:h] - 1.0, h / 4
    d_rev = f["revenue"] / 4 * ds.sum()
    d_cogs = f["cogs"] / 4 * fin["cogs_beta"] * ds.sum()
    d_opex = f["opex"] / 4 * fin["opex_beta"] * ds.sum()
    d_ebit = d_rev - d_cogs - d_opex
    tax = -fin["tax_rate"] * d_ebit
    # Working capital: collecting old invoices and running down stock releases
    # cash; paying suppliers' old invoices while buying less uses it.
    d_ar = f["receivables"] * (sales[h - 1] - 1.0)
    d_inv = f["inventory"] * (inv[h - 1] / inv_quarters - 1.0) if inv_quarters > 0 else 0.0
    d_ap = f["payables"] * (orders[h - 1] - 1.0)
    d_cash = d_ebit + tax - d_ar - d_inv + d_ap

    rev0, ebit0 = f["revenue"] * yrs, (f["revenue"] - f["cogs"] - f["opex"]) * yrs
    rev1, ebit1, ebitda0 = rev0 + d_rev, ebit0 + d_ebit, ebit0 + f["da"] * yrs
    ebitda1, interest = ebitda0 + d_ebit, f["interest"] * yrs
    net_debt0, net_debt1 = f["debt"] - f["cash"], f["debt"] - f["cash"] - d_cash
    r0, r1 = rating_index(ebit0, interest), rating_index(ebit1, interest)
    return {
        "revenue_base": rev0, "revenue_change": d_rev,
        "revenue_change_pct": d_rev / rev0 if rev0 else 0.0,
        "gross_margin_base": (rev0 - f["cogs"] * yrs) / rev0 if rev0 else None,
        "gross_margin_new": (rev1 - f["cogs"] * yrs - d_cogs) / rev1 if rev1 else None,
        "ebit_base": ebit0, "ebit_change": d_ebit,
        "op_margin_base": ebit0 / rev0 if rev0 else None,
        "op_margin_new": ebit1 / rev1 if rev1 else None,
        "ebitda_base": ebitda0, "ebitda_new": ebitda1,
        "cash_change": d_cash, "working_capital": -d_ar - d_inv + d_ap,
        "net_debt_base": net_debt0, "net_debt_new": net_debt1,
        "leverage_base": net_debt0 / ebitda0 * yrs if ebitda0 > 0 else None,
        "leverage_new": net_debt1 / ebitda1 * yrs if ebitda1 > 0 else None,
        "coverage_base": ebit0 / interest if interest else None,
        "coverage_new": ebit1 / interest if interest else None,
        "rating_base": RATING_BANDS[r0][1] if r0 is not None else None,
        "rating_new": RATING_BANDS[r1][1] if r1 is not None else None,
        "notches": r1 - r0 if r0 is not None else 0,
    }


def attribute(net: Network, paths: Paths, supplier: str, horizon: int = 4) -> dict[str, float]:
    """Split a supplier's sales change (as a fraction of its sales) by customer."""
    if horizon < 1:
        raise ValueError(f"horizon must be at least 1 quarter, got {horizon!r}")
    i = net.index[supplier]
    h = min(horizon, len(paths.felt))
    parts = net.W[i] * (paths.felt[:h] - 1.0).mean(axis=0)
    return {net.ids[c]: float(parts[c]) for c in np.where(np.abs(parts) > 1e-12)[0]}


def run(net: Network, fins: dict[str, dict], shocks: list[Shock],
        p: Params = Params(), horizon: int = 4) -> dict[str, dict]:
    if horizon < 1:
        raise ValueError(f"horizon must be at least 1 quarter, got {horizon!r}")
    paths = simulate(net, shocks, p)
    direct = simulate(net, shocks, Params(p.theta, p.same_quarter, p.quarters, False))
    # A company that cuts orders by choice also carries less stock, which is not
    # modelled, so its own payables are left alone too.
    chose = {s.company for s in shocks if s.kind == "orders"}
    out = {}
    for k, fin in fins.items():
        i = net.index[k]
        bought = paths.sales if k in chose else paths.orders
        r = financials(fin, paths.sales[:, i], bought[:, i], paths.inventory[:, i],
                       net.inv_quarters[i], horizon)
        r["direct_change"] = fin["revenue"] / 4 * (direct.sales[:horizon, i] - 1).sum()
        r["indirect_change"] = r["revenue_change"] - r["direct_change"]
        r["sales_path"] = paths.sales[:, i].tolist()
        r["by_customer"] = attribute(net, paths, k, horizon)
        out[k] = r
    return out
