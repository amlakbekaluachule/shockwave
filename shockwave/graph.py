"""Assemble the network as it was known on a given day."""
from __future__ import annotations

import json
from datetime import date
from functools import lru_cache
from pathlib import Path

import numpy as np

from .calibrate import cost_betas
from .engine import Network
from .extract import CUSTOMERS, DISTRIBUTORS
from .universe import COMPANIES

DATA = Path(__file__).parent.parent / "data"
# Stopped reporting; kept for history, left out of today's network.
RETIRED = {"QRVO": "2026-10-01"}   # combined with Skyworks in October 2026
TAX = 0.21  # US federal rate, applied to the change in profit


@lru_cache
def filings() -> list[dict]:
    return json.loads((DATA / "links.json").read_text())


@lru_cache
def statements() -> dict:
    return json.loads((DATA / "financials.json").read_text())


@lru_cache
def panel(asof: str = "9999-12-31") -> dict[str, list[dict]]:
    """Annual results as first reported, limited to filings made by `asof`."""
    return {t: [r for r in s["annual"] if r["filed"] <= asof] for t, s in statements().items()}


@lru_cache
def quarters() -> dict[str, dict[str, dict[str, float]]]:
    return {t: s["quarterly"] for t, s in statements().items()}


def days(a: str, b: str) -> int:
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def latest_filing(ticker: str, asof: str, max_age: int = 500) -> dict | None:
    """The newest annual report published by `asof`, unless it is stale."""
    fs = [f for f in filings() if f["supplier"] == ticker and f["filed"] <= asof and f["period"]]
    f = max(fs, key=lambda f: f["period"], default=None)
    return f if f and days(f["period"], asof) <= max_age else None


def build(asof: str = "9999-12-31", today: str | None = None) -> dict:
    """Everything the engine needs, from filings dated on or before `asof`.

    Returns net, fins (dollars per company), links (with sources), hidden
    (large customers the filing does not name) and notes on filled gaps.
    """
    ref = today or asof
    pan, betas = panel(asof), cost_betas(panel(asof), asof)
    fins, links, hidden, notes = {}, [], [], {}
    for t in COMPANIES:
        f = latest_filing(t, ref)
        rows = pan[t]
        if not f or not rows or ref >= RETIRED.get(t, "9999"):
            continue
        r = min(rows, key=lambda r: abs(days(r["end"], f["period"])))
        if abs(days(r["end"], f["period"])) > 10 or r["cogs"] is None or r["opex"] is None:
            continue
        fin = {k: r[k] for k in ("revenue", "cogs", "opex", "da", "interest", "cash", "debt",
                                 "receivables", "inventory", "payables", "op_income", "ocf", "capex")}
        fin |= {"period": f["period"], "filed": f["filed"], "url": f["url"], "tax_rate": TAX, **betas[t]}
        notes[t] = [k for k in ("receivables", "inventory", "payables", "da", "cash", "interest") if r[k] is None]
        fins[t] = fin
        for l in f["links"]:
            row = {"supplier": t, "period": f["period"], "filed": f["filed"], "url": f["url"], **l}
            (hidden if l["customer"].startswith("anon:") else links).append(row)
    # Fill a missing working-capital line with the group's typical ratio.
    for k, base in (("receivables", "revenue"), ("inventory", "cogs"), ("payables", "cogs")):
        typical = float(np.median([f[k] / f[base] for f in fins.values() if f[k]]))
        for f in fins.values():
            if f[k] is None:
                f[k] = typical * f[base]
    ids = sorted(set(fins) | {l["customer"] for l in links})
    ix = {k: i for i, k in enumerate(ids)}
    W = np.zeros((len(ids), len(ids)))
    for l in links:
        W[ix[l["supplier"]], ix[l["customer"]]] = l["share"]
    # Two filings-based shares can overlap (a distributor and the end customer
    # it serves), so a total above 100% is scaled back.
    over = np.maximum(W.sum(axis=1), 1.0)
    W /= over[:, None]
    q = {t: 4 * f["inventory"] / f["cogs"] for t, f in fins.items()}
    typical = float(np.median(list(q.values())))
    net = Network(ids, W, [q.get(k, typical) for k in ids])
    return {"net": net, "fins": fins, "links": links, "hidden": hidden, "notes": notes,
            "group_betas": betas["_group"], "typical_inventory": typical}


def name(k: str) -> str:
    return COMPANIES[k][1] if k in COMPANIES else CUSTOMERS[k][0]


def group(k: str) -> str:
    return COMPANIES[k][2] if k in COMPANIES else "Distributor" if k in DISTRIBUTORS else "Customer outside the SEC data"


def window(series: dict[str, float], start: str, end: str) -> float | None:
    """Sum of the four quarters that best cover (start, end]; None if any are missing."""
    got = [v for e, v in series.items() if days(start, e) > 45 and days(e, end) >= -45]
    return sum(got) if len(got) == 4 else None


def purchases(t: str) -> dict[str, float]:
    """What a company bought: cost of sales plus the change in its inventory."""
    q = quarters()[t]
    inv = list(q["inventory"].items())
    prev = {b[0]: a for a, b in zip(inv, inv[1:]) if 80 <= days(a[0], b[0]) <= 105}
    return {e: c + q["inventory"][e] - prev[e][1] for e, c in q["cogs"].items()
            if e in prev and e in q["inventory"]}
