"""Does the network predict anything? Four tests, each against a dumb baseline.

  links   When a customer buys less, does that supplier's revenue from that
          customer fall by the same percentage?
  firms   Every supplier, every year: take the customer shares from last year's
          annual report and see whether they explain this year's sales growth.
          Nothing is fitted in this test.
  tiers   Shock only a middle company (say Lam Research) and see whether the
          model carries it through to that company's own suppliers.
  profit  Given the sales change, does the cost model get operating profit right?

These are conditional tests. The size of the customer's cut is taken as known,
because Shockwave answers "if X cuts, who is hurt?" and does not forecast
whether X will cut. Shares are always the prior year's. (That report comes out
about two months into the year being tested, so this is not a trading test.)

Run:  python -m shockwave.backtest
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from functools import lru_cache

import numpy as np

from .calibrate import cost_betas, fit_lag, fit_theta, yoy
from .engine import Params, Shock, financials, simulate
from .graph import DATA, build, days, filings, name, panel, purchases, quarters, window
from .universe import COMPANIES

FIRM = ("tagged", "table", "sentence", "unmasked")   # links with an exact percentage
SPLIT = "2019-01-01"                                  # parameters are fitted before this


# A company that splits in two has not cut its orders. Windows ending inside
# these dates are skipped for the customer named.
SPINOFFS = {"HPQ": ("2015-11-01", "2016-10-31"), "WDC": ("2025-02-01", "2026-01-31")}


def back(d: str, n: int = 365) -> str:
    return (date.fromisoformat(d) - timedelta(days=n)).isoformat()


def customer_growth(c: str, start: str, end: str) -> float | None:
    a, b = SPINOFFS.get(c, ("9999", "0000"))
    if start < b and end > a:
        return None
    return growth(bought()[c], start, end)


@lru_cache
def bought() -> dict:
    return {t: purchases(t) for t in COMPANIES}


def growth(series: dict, start: str, end: str) -> float | None:
    """Four quarters in (start, end] against the four before."""
    now, then = window(series, start, end), window(series, back(start), start)
    return now / then - 1 if now and then and then > 0 and now > 0 else None


def links_test() -> dict:
    by: dict[str, list] = {}
    for f in filings():
        if f["period"]:
            by.setdefault(f["supplier"], []).append(f)
    rows = []
    for s, fs in by.items():
        rev = {r["end"]: r["revenue"] for r in panel()[s]}
        fs = sorted(fs, key=lambda f: f["period"])
        for a, b in zip(fs, fs[1:]):
            if not 340 < days(a["period"], b["period"]) < 390 or not {a["period"], b["period"]} <= set(rev):
                continue
            A = {l["customer"]: l["share"] for l in a["links"] if l["method"] in FIRM}
            B = {l["customer"]: l["share"] for l in b["links"] if l["method"] in FIRM}
            for c in A.keys() & B.keys() & COMPANIES.keys():
                g = customer_growth(c, a["period"], b["period"])
                if g is not None:
                    y = np.log(B[c] * rev[b["period"]] / (A[c] * rev[a["period"]]))
                    rows.append((s, c, b["period"], float(np.log1p(g)), float(y)))
    keep = [r for r in rows if abs(r[3]) < .7 and abs(r[4]) < 1]
    x, y = np.array([r[3] for r in keep]), np.array([r[4] for r in keep])
    pairs = np.array([r[0] + r[1] for r in keep])
    rng, u = np.random.default_rng(1), np.unique(pairs)
    where = {p: np.where(pairs == p)[0] for p in u}
    boot = []
    for _ in range(1000):
        i = np.concatenate([where[p] for p in rng.choice(u, len(u))])
        boot.append(np.polyfit(x[i], y[i], 1)[0])
    return {"slope": float(np.polyfit(x, y, 1)[0]), "low": float(np.quantile(boot, .05)), "high": float(np.quantile(boot, .95)),
            "corr": float(np.corrcoef(x, y)[0, 1]), "n": len(keep), "pairs": len(u),
            "points": [dict(supplier=r[0], customer=r[1], period=r[2], x=r[3], y=r[4]) for r in keep]}


def behaviour(asof: str) -> dict:
    """Fit inventory speed, supplier lag and cost response on data up to `asof`."""
    theta = fit_theta(quarters(), asof)
    rows = []
    by: dict[str, list] = {}
    for f in filings():
        if f["period"]:
            by.setdefault(f["supplier"], []).append(f)
    for s, fs in by.items():
        for e in quarters()[s]["revenue"]:
            y = yoy(quarters()[s]["revenue"], e) if e <= asof else None
            known = [f for f in fs if f["filed"] < e and days(f["period"], e) < 460]
            if y is None or abs(y) > .7 or not known:
                continue
            ls = [l for l in max(known, key=lambda f: f["period"])["links"] if l["customer"] in COMPANIES]
            if sum(l["share"] for l in ls) < .1:
                continue
            xs = []
            for d in (e, back(e, 91)):
                g = [(l["share"], yoy(bought()[l["customer"]], d)) for l in ls]
                xs.append(None if any(v is None for _, v in g) else sum(w * np.clip(v, -.7, .7) for w, v in g))
            if None not in xs:
                rows.append((s, e, y, *xs))
    return {"theta": theta, "lag": fit_lag(rows), "costs": cost_betas(panel(asof), asof)["_group"]}


def firms_test() -> dict:
    rows = []
    for f in filings():
        s, start = f["supplier"], f["period"]
        named = [l for l in f["links"] if l["customer"] in COMPANIES]
        if not start or not named:
            continue
        end = (date.fromisoformat(start) + timedelta(days=364)).isoformat()
        rev = quarters()[s]["revenue"]
        actual = growth(rev, start, end)
        if actual is None or abs(actual) > .6:          # larger moves are mostly mergers
            continue
        shock, covered = 0.0, 0.0
        for l in named:
            g = customer_growth(l["customer"], start, end)
            if g is not None:
                shock += l["share"] * float(np.clip(g, -.6, .6))
                covered += l["share"]
        if covered < .10:
            continue
        others = [growth(quarters()[t]["revenue"], start, end) for t in COMPANIES if t != s]
        market = float(np.median([g for g in others if g is not None]))
        rows.append(dict(supplier=s, start=start, end=end, actual=actual, exposure=covered, shock=shock,
                         market=market, model=shock + (1 - covered) * market))
    out = {"rows": rows, "all": _score(rows), "after_split": _score([r for r in rows if r["start"] >= SPLIT]),
           "customer_cut": _score([r for r in rows if r["shock"] <= -.02]),
           "heavy": _score([r for r in rows if r["exposure"] >= .30])}
    return out


def _score(rows: list[dict]) -> dict:
    if len(rows) < 5:
        return {"n": len(rows)}
    a, m, k, sh = (np.array([r[x] for r in rows]) for x in ("actual", "model", "market", "shock"))
    mae = lambda e: float(np.abs(e).mean())
    who = np.array([r["supplier"] for r in rows])
    rng, u = np.random.default_rng(2), np.unique(who)
    where = {w: np.where(who == w)[0] for w in u}
    gain = []
    for _ in range(1000):
        i = np.concatenate([where[w] for w in rng.choice(u, len(u))])
        gain.append(np.abs(a[i] - k[i]).mean() - np.abs(a[i] - m[i]).mean())
    same = np.sign(a - k) == np.sign(m - k)               # beat or lag the industry?
    return {"n": len(rows), "suppliers": len(u), "mae_model": mae(a - m), "mae_market": mae(a - k), "mae_zero": mae(a),
            "gain": mae(a - k) - mae(a - m), "gain_low": float(np.quantile(gain, .05)), "gain_high": float(np.quantile(gain, .95)),
            "corr_model": float(np.corrcoef(a, m)[0, 1]), "corr_market": float(np.corrcoef(a, k)[0, 1]),
            "direction": float(same.mean())}


# One entry per episode. The window is the four quarters after `start`.
EPISODES = [
    dict(id="memory2019", title="Chipmakers cut equipment spending, 2019", start="2018-12-31", middle=["LRCX", "AMAT"]),
    dict(id="memory2023", title="Memory slump hits equipment makers, 2023", start="2022-12-31", middle=["LRCX", "AMAT"]),
    dict(id="apple2019", title="iPhone slowdown, 2019", start="2018-12-31", middle=["AAPL"]),
    dict(id="pc2023", title="PC slump, 2023", start="2022-09-30", middle=["HPQ", "DELL"]),
    dict(id="network2023", title="Network gear stock clear-out, 2023-24", start="2023-06-30", middle=["CSCO", "CIEN", "INFN"]),
]


def tiers_test(p: Params) -> list[dict]:
    """Feed in only the middle company's own sales change; the model does the rest."""
    out = []
    for ep in EPISODES:
        start = ep["start"]
        end = (date.fromisoformat(start) + timedelta(days=364)).isoformat()
        b = build(start)
        shocks = []
        for m in ep["middle"]:
            g = growth(quarters()[m]["revenue"], start, end)
            if m in b["net"].index and g is not None:
                shocks.append(Shock(m, g, "demand", 4))
        paths = simulate(b["net"], shocks, p)
        rows = []
        for l in b["links"]:
            if l["customer"] not in ep["middle"]:
                continue
            s = l["supplier"]
            if any(r["supplier"] == s for r in rows) or s in ep["middle"]:
                continue
            act = growth(quarters()[s]["revenue"], start, end)
            if act is None:
                continue
            i = b["net"].index[s]
            share = sum(x["share"] for x in b["links"] if x["supplier"] == s and x["customer"] in ep["middle"])
            rows.append(dict(supplier=s, share=share, model=float(paths.sales[:4, i].mean() - 1), actual=act,
                             revenue=window(quarters()[s]["revenue"], back(start), start)))
        out.append({**ep, "end": end, "shocks": {s.company: s.size for s in shocks},
                    "purchases": {m: growth(bought()[m], start, end) for m in ep["middle"]},
                    "model_purchases": {m: float(paths.orders[:4, b["net"].index[m]].mean() - 1) for m in ep["middle"] if m in b["net"].index},
                    "rows": sorted(rows, key=lambda r: r["model"])})
    return out


def severe_theta(eps: list[dict]) -> dict:
    """The inventory-cutting speed that would reproduce each bad episode.

    The typical speed is far too gentle for a real panic: in 2023 Lam's sales
    fell 25% but its purchases fell 39%. This is a stress setting fitted to
    those episodes, so it is not evidence that the model predicts them.
    """
    out = {}
    for ep in eps:
        b = build(ep["start"])
        for m, sales in ep["shocks"].items():
            bought_ = ep["purchases"][m]
            if sales > -.04 or bought_ is None or bought_ > sales - .02:
                continue
            i, best = b["net"].index[m], None
            for th in np.arange(0, 1.01, .02):
                o = simulate(b["net"], [Shock(m, sales, "demand", 4)], Params(theta=th)).orders[:4, i].mean() - 1
                if best is None or abs(o - bought_) < best[1]:
                    best = (float(th), abs(o - bought_), float(o))
            out[f"{m} {ep['start'][:4]}"] = {"theta": best[0], "sales": sales, "purchases": bought_, "model": best[2]}
    return {"cases": out, "theta": float(np.median([c["theta"] for c in out.values()]))}


def profit_test() -> dict:
    """Actual sales change in, operating-profit change out, for down years only."""
    rows, cache = [], {}
    for t, rs in panel().items():
        for a, b in zip(rs, rs[1:]):
            if None in (a["cogs"], a["opex"], b["op_income"], a["op_income"]) or a["end"] < "2013":
                continue
            g = b["revenue"] / a["revenue"] - 1
            if not -.5 < g < -.03 or days(a["end"], b["end"]) > 390:
                continue
            yr = a["filed"][:4]
            if yr not in cache:
                cache[yr] = cost_betas(panel(yr + "-01-01"), yr + "-01-01")
            be = cache[yr][t]
            r0 = a["revenue"]
            pred = g - (a["cogs"] * be["cogs_beta"] + a["opex"] * be["opex_beta"]) / r0 * g
            keep = a["op_income"] / r0 * g                 # baseline: margin stays the same
            fixed = g                                      # baseline: no cost falls at all
            act = (b["op_income"] - a["op_income"]) / r0
            rows.append(dict(company=t, period=b["end"], sales=g, model=pred, same_margin=keep, all_fixed=fixed, actual=act))
    a = np.array([r["actual"] for r in rows])
    err = {k: float(np.median(np.abs(a - np.array([r[k] for r in rows])))) for k in ("model", "same_margin", "all_fixed")}
    bias = {k: float(np.median(np.array([r[k] for r in rows]) - a)) for k in ("model", "same_margin", "all_fixed")}
    return {"n": len(rows), "median_error": err, "median_bias": bias, "rows": rows}


def main():
    early, full = behaviour(SPLIT), behaviour("9999-12-31")
    p = Params(theta=early["theta"]["theta"], same_quarter=early["lag"]["same_quarter"])
    res = {"behaviour_before_split": early, "behaviour": full, "links": links_test(), "firms": firms_test(),
           "tiers": tiers_test(p), "profit": profit_test()}
    res["severe"] = severe_theta(res["tiers"])
    (DATA / "backtest.json").write_text(json.dumps(res))
    show = lambda d: {k: round(v, 3) if isinstance(v, float) else v for k, v in d.items() if k not in ("rows", "points")}
    print("behaviour before split", show(early["theta"]), show(early["lag"]), show(early["costs"]))
    print("behaviour all years   ", show(full["theta"]), show(full["lag"]), show(full["costs"]))
    print("links ", show(res["links"]))
    for k in ("all", "after_split", "customer_cut", "heavy"):
        print("firms ", k, show(res["firms"][k]))
    for e in res["tiers"]:
        print("tiers ", e["title"], show(e["shocks"]), "purchases", e["purchases"], "model", show(e["model_purchases"]))
        for r in e["rows"]:
            print(f"        {name(r['supplier']):24} share {r['share']:.0%}  model {r['model']:+.1%}  actual {r['actual']:+.1%}")
    print("severe", res["severe"])
    print("profit", {k: v for k, v in res["profit"].items() if k != "rows"})


if __name__ == "__main__":
    main()
