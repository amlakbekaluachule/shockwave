"""Estimate the model's behaviour from history instead of guessing it.

Two questions:
  1. When sales fall 10%, how much do costs fall?  (cogs_beta, opex_beta)
  2. How fast do companies close an inventory gap?  (theta)
"""
from __future__ import annotations

from datetime import date

import numpy as np


def _growth(rows, field):
    """(year-end, revenue change, field change) for consecutive clean years."""
    out = []
    for a, b in zip(rows, rows[1:]):
        if not a.get(field) or not b.get(field) or a[field] <= 0 or b[field] <= 0:
            continue
        gr, gf = np.log(b["revenue"] / a["revenue"]), np.log(b[field] / a[field])
        # Moves this large are usually mergers or spin-offs, not operations.
        if abs(gr) < 0.5 and abs(gf) < 0.7:
            out.append((b["end"], gr, gf))
    return out


def cost_betas(panel: dict[str, list[dict]], asof: str = "9999-12-31") -> dict[str, dict]:
    """How much each company's costs move per 1% change in sales.

    A single company has few down years, so its own slope is blended with the
    group's. The blend leans on the company only as far as its data is precise
    (a random-effects, or "shrinkage", estimate).
    """
    out: dict[str, dict] = {t: {} for t in panel}
    for field, name in (("cogs", "cogs_beta"), ("opex", "opex_beta")):
        est = {}
        for t, rows in panel.items():
            g = [x for x in _growth(rows, field) if x[0] <= asof]
            if len(g) >= 5:
                x, y = np.array([a[1] for a in g]), np.array([a[2] for a in g])
                sxx = ((x - x.mean()) ** 2).sum()
                if sxx < 0.02:
                    continue
                b = ((x - x.mean()) * (y - y.mean())).sum() / sxx
                res = y - y.mean() - b * (x - x.mean())
                est[t] = (b, max((res ** 2).sum() / (len(x) - 2) / sxx, 1e-4))
        b, v = np.array([e[0] for e in est.values()]), np.array([e[1] for e in est.values()])
        w = 1 / v                                   # DerSimonian-Laird
        mean = (w * b).sum() / w.sum()
        q = (w * (b - mean) ** 2).sum()
        tau2 = max(0.0, (q - len(b) + 1) / (w.sum() - (w ** 2).sum() / w.sum()))
        w = 1 / (v + tau2)
        mean = (w * b).sum() / w.sum()
        for t in panel:
            own, var = est.get(t, (mean, np.inf))
            k = tau2 / (tau2 + var) if tau2 + var > 0 and np.isfinite(var) else 0.0
            out[t][name] = float(np.clip(k * own + (1 - k) * mean, 0.0, 1.2))
            out[t][name + "_weight"] = float(k)
        out.setdefault("_group", {})[name] = float(mean)
    return out


def fit_theta(quarters: dict[str, dict], asof: str = "9999-12-31") -> dict:
    """Regress each quarter's inventory change on last quarter's inventory gap.

    gap = (normal days of stock) x (current cost of sales) - stock on hand
    change in stock = theta x gap
    """
    xs, ys, who = [], [], []
    for t, q in quarters.items():
        ends = [e for e in q["cogs"] if e in q["inventory"] and e <= asof]
        for i in range(5, len(ends)):
            e0, e1 = ends[i - 1], ends[i]
            if not 80 <= (date.fromisoformat(e1) - date.fromisoformat(e0)).days <= 105:
                continue
            c = [q["cogs"][e] for e in ends[i - 5:i]]
            inv = [q["inventory"][e] for e in ends[i - 5:i]]
            if min(c) <= 0 or min(inv) <= 0 or q["cogs"][e1] <= 0:
                continue
            normal = np.median(np.array(inv[:-1]) / np.array(c[:-1]))   # prior year only
            gap = normal * q["cogs"][e1] - q["inventory"][e0]
            change = q["inventory"][e1] - q["inventory"][e0]
            scale = q["inventory"][e0]
            if abs(change / scale) < 0.5 and abs(gap / scale) < 1.0:
                xs.append(gap / scale), ys.append(change / scale), who.append(t)
    x, y, who = np.array(xs), np.array(ys), np.array(who)

    def slope(m):
        X = np.c_[x[m], np.ones(m.sum())]
        return np.linalg.lstsq(X, y[m], rcond=None)[0][0]

    theta = slope(np.ones(len(x), bool))
    rng, names = np.random.default_rng(7), np.unique(who)
    groups = {n: np.where(who == n)[0] for n in names}
    boot = []
    for _ in range(400):                            # resample whole companies
        idx = np.concatenate([groups[n] for n in rng.choice(names, len(names))])
        boot.append(np.polyfit(x[idx], y[idx], 1)[0])
    down = x < 0
    return {"theta": float(theta), "low": float(np.quantile(boot, .05)), "high": float(np.quantile(boot, .95)),
            "theta_when_overstocked": float(slope(down)), "n": len(x), "companies": len(names)}


def yoy(series: dict[str, float], end: str) -> float | None:
    """Log growth on the same quarter a year earlier, near `end`."""
    def near(target, lo, hi):
        c = [e for e in series if lo <= (date.fromisoformat(target) - date.fromisoformat(e)).days <= hi]
        return min(c, key=lambda e: abs((date.fromisoformat(target) - date.fromisoformat(e)).days)) if c else None
    a = near(end, -45, 45)
    b = near(a, 350, 380) if a else None
    if not b or series[a] <= 0 or series[b] <= 0:
        return None
    return float(np.log(series[a] / series[b]))


def fit_lag(rows: list[tuple]) -> dict:
    """How quickly do suppliers feel a customer's cut?

    rows: (supplier, quarter-end, supplier growth, customer purchases growth this
    quarter, same one quarter earlier), customers weighted by revenue share.
    Year effects remove the industry cycle that moves everyone together.
    """
    y, x = np.array([r[2] for r in rows]), np.array([r[3:5] for r in rows])
    years = np.array([r[1][:4] for r in rows])
    D = (years[:, None] == np.unique(years)).astype(float)
    b = np.linalg.lstsq(np.c_[x, D], y, rcond=None)[0]
    return {"now": float(b[0]), "next": float(b[1]), "n": len(rows),
            "same_quarter": float(np.clip(b[0] / (b[0] + b[1]), 0, 1))}
