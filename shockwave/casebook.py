"""A casebook of historical episodes, scored honestly.

``backtest.py`` runs the statistical tests.  This module does something
smaller and more uncomfortable: it takes individual, named historical
episodes -- a real slump, a real supplier, a real year -- and puts the
model's number next to what actually happened, one case at a time,
including the misses.  Aggregate scores can hide a bad case inside a
good average; a casebook cannot.

Cases are read out of ``data/backtest.json`` (the tiers test: the model
was told only that the company in the middle lost sales, and had to
work out what its suppliers would lose, using the prior year's filing
shares).  Nothing in this module fits, tunes or adjusts anything: the
model column is copied from the backtest output exactly as generated,
and the error columns are arithmetic on the two published numbers.  If
the backtest is regenerated and a case moves, the casebook moves with
it -- the tests check that the casebook agrees with the file, not with
any hard-coded expectation of what the model *should* have said.

The headline case is the one the README already owns up to:

* **Ultra Clean (UCTT), memory slump 2023.**  Model -10%, actual -27%.
  The model understated the loss by about 17 points.  The mechanism is
  documented in ``backtest.severe_theta``: in a real slump, the middle
  companies cut *purchases* far faster than their sales fall (Lam's
  sales fell 25% in 2023 while its purchases fell 39%), and the model's
  normal-times inventory speed cannot see that coming.

Two further cases from the same test are included so the headline case
is not cherry-picked in either direction:

* **Ichr (ICHR), chip-equipment downturn 2019.**  Model -11%, actual
  -25%: the same failure mode, four years earlier -- a second
  documented underestimate, not a one-off.
* **Ultra Clean (UCTT), 2019.**  Model -10%, actual -3%: the opposite
  error.  The model braced for damage that mostly did not arrive,
  because Ultra Clean's other customers and end markets held up.  A
  model that only ever missed in one direction would be biased; this
  one is merely imprecise, and the casebook shows both signs.
"""
from __future__ import annotations

import json

from .graph import DATA

# (episode id in backtest.json, supplier ticker, short label)
CASES = [
    ("memory2023", "UCTT", "Ultra Clean in the 2023 memory slump"),
    ("memory2019", "ICHR", "Ichr in the 2019 equipment downturn"),
    ("memory2019", "UCTT", "Ultra Clean in 2019: the overestimate"),
]


def _tiers() -> dict[str, dict]:
    bt = json.loads((DATA / "backtest.json").read_text())
    return {e["id"]: e for e in bt["tiers"]}


def load_cases() -> list[dict]:
    """The documented cases, with errors computed from the source data.

    Errors are in percentage points of the supplier's sales growth:
    ``error`` is model minus actual (negative = the model understated
    the loss for a falling supplier), ``abs_error`` its magnitude, and
    ``ratio`` the model's move as a fraction of the actual move.
    """
    tiers = _tiers()
    out = []
    for ep_id, ticker, label in CASES:
        ep = tiers[ep_id]
        row = next(r for r in ep["rows"] if r["supplier"] == ticker)
        model, actual = float(row["model"]), float(row["actual"])
        out.append({
            "episode": ep_id,
            "title": ep["title"],
            "window": f"{ep['start']} to {ep['end']}",
            "supplier": ticker,
            "label": label,
            "share_exposed": float(row["share"]),
            "model": model,
            "actual": actual,
            "error": model - actual,
            "abs_error": abs(model - actual),
            "ratio": model / actual if actual else None,
            "verdict": ("understated the loss" if model > actual and actual < 0
                        else "overstated the loss" if model < actual and actual < 0
                        else "same sign, wrong size"),
        })
    return out


def summary(cases: list[dict] | None = None) -> dict:
    """Aggregate the casebook -- reported alongside, never instead of, the cases."""
    cases = cases if cases is not None else load_cases()
    errs = [c["error"] for c in cases]
    return {
        "n": len(cases),
        "mean_signed_error": sum(errs) / len(errs),
        "mean_abs_error": sum(abs(e) for e in errs) / len(errs),
        "worst_case": max(cases, key=lambda c: c["abs_error"])["label"],
        "understatements": sum(1 for c in cases if c["verdict"] == "understated the loss"),
        "overstatements": sum(1 for c in cases if c["verdict"] == "overstated the loss"),
    }


def format_casebook(cases: list[dict] | None = None) -> str:
    """Plain-text casebook, for the CLI and the README."""
    cases = cases if cases is not None else load_cases()
    lines = ["Historical casebook (model told only the middle company's sales change)",
             ""]
    for c in cases:
        lines.append(f"{c['label']}  [{c['window']}]")
        lines.append(f"  share of sales exposed: {c['share_exposed']:.0%}")
        lines.append(f"  model {c['model']:+.1%}   actual {c['actual']:+.1%}   "
                     f"error {c['error']:+.1%}  -- {c['verdict']}")
    s = summary(cases)
    lines.append("")
    lines.append(f"Across {s['n']} cases the average miss is "
                 f"{s['mean_abs_error'] * 100:.1f} points; "
                 f"{s['understatements']} understated, {s['overstatements']} overstated. "
                 "Nothing here is tuned: the model column is the backtest output as generated.")
    return "\n".join(lines)


if __name__ == "__main__":
    print(format_casebook())
