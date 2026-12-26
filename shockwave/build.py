"""Read every filing and write data/links.json: who buys from whom, by year.

Run:  python -m shockwave.build     (set SHOCKWAVE_CONTACT first; see edgar.py)
"""
from __future__ import annotations

import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from . import edgar, facts
from .extract import CUSTOMERS, as_dict, extract
from .universe import COMPANIES

DATA = Path(__file__).parent.parent / "data"


def _read(job):
    t, f, revenue = job
    r = extract(edgar.filing_html(f), f["period"] or f["filed"], t, revenue)
    return {"supplier": t, "period": f["period"], "filed": f["filed"], "url": edgar.filing_url(f),
            "links": [as_dict(x) for x in r["best"]], "all": [as_dict(x) for x in r["all"]],
            "past": r["past"], "same": r["same"]}


EXACT = ("tagged", "table", "sentence", "unmasked", "likely")


def fingerprint(label: str, past: dict, earlier: dict[str, dict]) -> tuple[str, str] | None:
    """Work out who "Customer A" is from the prior-year figures printed beside it.

    If this year's filing says "Customer A: 27%, last year 15.4%" and last
    year's filing said "Google: 15.4%", Customer A is Google. Every overlapping
    year must match, and exactly one named and one unnamed customer may fit.
    `earlier` maps a year-end month to {customer: share} from older filings.

    Returns (customer, "unmasked") when a figure printed to a tenth of a percent
    matches or two separate years match, else (customer, "likely").
    """
    mine = {m: v for m, v in past.get(label, {}).items() if m in earlier}
    if not mine:
        return None
    def fits(customer, figures):
        return all(abs(earlier[m].get(customer, -1) - v) < 6e-4 for m, v in figures.items())
    hits = {c for m in mine for c in earlier[m] if fits(c, mine)}
    if len(hits) != 1:
        return None
    who = hits.pop()
    if sum(fits(who, {m: v for m, v in p.items() if m in earlier}) for p in past.values()
           if any(m in earlier for m in p)) != 1:
        return None
    precise = any(abs(v * 100 - round(v * 100)) > 1e-6 for v in mine.values())
    return who, "unmasked" if precise or len(mine) > 1 else "likely"


def unmask(filings: list[dict]) -> dict:
    """Name unnamed customers where the fingerprint is unique, and grade the
    method on filings that also name the customer somewhere else in the text."""
    by: dict[str, list[dict]] = {}
    for f in filings:
        if f["period"]:
            by.setdefault(f["supplier"], []).append(f)
    found, right, wrong = 0, [], []
    for fs in by.values():
        fs.sort(key=lambda f: f["period"])
        earlier: dict[str, dict] = {}
        for f in fs:
            for label, truth in f["same"].items():
                guess = fingerprint(label, f["past"], earlier)
                if guess:
                    (right if guess[0] == truth else wrong).append((f["supplier"], f["period"], label, *guess, truth))
            have = {l["customer"] for l in f["links"]}
            for l in f["links"]:
                if not l["customer"].startswith("anon:"):
                    continue
                guess = fingerprint(l["customer"], f["past"], earlier)
                if guess and guess[0] not in have:
                    old = ", ".join(f"{v:.1%} in {m[:4]}" for m, v in sorted(f["past"][l["customer"]].items()) if m in earlier)
                    l["quote"] = (f"Listed only as “{l['customer'][5:]}”. The earlier share printed beside it ({old}) "
                                  f"matches {CUSTOMERS[guess[0]][0]} in a previous annual report, and no other customer.")
                    l["customer"], l["method"] = guess
                    have.add(guess[0])
                    found += 1
            earlier[f["period"][:7]] = {l["customer"]: l["share"] for l in f["links"]
                                        if not l["customer"].startswith("anon:") and l["method"] in EXACT}
    return {"found": found, "checked": len(right) + len(wrong), "right": len(right), "wrong": wrong}


def save_financials():
    """Write the parsed statements so everything downstream runs offline."""
    out = {}
    for t, (cik, *_) in COMPANIES.items():
        out[t] = {"annual": facts.annual(cik),
                  "quarterly": {f: facts.quarterly(cik, f) for f in ("revenue", "cogs", "inventory")}}
    (DATA / "financials.json").write_text(json.dumps(out))


def main():
    DATA.mkdir(exist_ok=True)
    save_financials()
    jobs = []
    for t, (cik, *_) in COMPANIES.items():
        rev = {r["end"]: r["revenue"] for r in facts.annual(cik)}
        jobs += [(t, f, rev.get(f["period"])) for f in edgar.annual_filings(cik) if f["filed"] >= "2010-01-01"]
    with ProcessPoolExecutor() as pool:
        out = list(pool.map(_read, jobs, chunksize=4))
    (DATA / "raw.json").write_text(json.dumps(out))
    finish(out)


def finish(out: list[dict]):
    check = unmask(out)
    (DATA / "unmask_check.json").write_text(json.dumps(check))
    (DATA / "findings.json").write_text(json.dumps([{k: f[k] for k in ("supplier", "period", "all")} for f in out]))
    (DATA / "links.json").write_text(json.dumps([{k: f[k] for k in ("supplier", "period", "filed", "url", "links", "past", "same")} for f in out], indent=0))
    links = [l for f in out for l in f["links"]]
    named = [l for l in links if not l["customer"].startswith("anon:")]
    print(f"{len(out)} filings, {len(named)} named links, {len(links) - len(named)} unnamed")
    print("unmasking", check)


if __name__ == "__main__":
    main()
