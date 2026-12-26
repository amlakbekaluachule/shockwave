"""Write web/data.js, the file the website reads.

Run:  python -m shockwave.export 2026-12-26
"""
from __future__ import annotations

import json
import sys
from functools import lru_cache
from pathlib import Path

from .extract import DISTRIBUTORS
from .graph import DATA, build, filings, group, name

WEB = Path(__file__).parent.parent / "web"


@lru_cache
def _found() -> dict:
    return {(f["supplier"], f["period"]): f["all"] for f in json.loads((DATA / "findings.json").read_text())}


def source_quote(l: dict) -> str:
    """Prefer the filing's own sentence over the name of a machine tag."""
    if l["method"] != "tagged":
        return l["quote"]
    same = [x for x in _found()[l["supplier"], l["period"]] if x["customer"] == l["customer"]
            and x["method"] in ("sentence", "table") and abs(x["share"] - l["share"]) < .006]
    return min(same, key=lambda x: x["method"] != "sentence")["quote"] if same else l["quote"]


def main(asof: str):
    b, bt = build(asof), json.loads((DATA / "backtest.json").read_text())
    check = json.loads((DATA / "unmask_check.json").read_text())
    net = b["net"]
    beh = bt["behaviour"]
    all_links = [l for f in filings() for l in f["links"]]
    trim = lambda d: {k: v for k, v in d.items() if k not in ("rows", "points")}
    out = {
        "asof": asof,
        "ids": net.ids, "inv": [round(float(x), 5) for x in net.inv_quarters],
        "names": {k: name(k) for k in net.ids}, "groups": {k: group(k) for k in net.ids},
        "distributors": sorted(DISTRIBUTORS & set(net.ids)),
        "links": [dict(s=net.index[l["supplier"]], c=net.index[l["customer"]],
                       w=float(net.W[net.index[l["supplier"]], net.index[l["customer"]]]),
                       low=l["low"], high=l["high"], method=l["method"], quote=source_quote(l), url=l["url"], period=l["period"])
                  for l in b["links"]],
        "hidden": [dict(s=l["supplier"], label=l["customer"][5:], w=l["share"]) for l in b["hidden"]],
        "fins": b["fins"], "estimated": {k: v for k, v in b["notes"].items() if v},
        "params": {"typical": round(beh["theta"]["theta"], 4), "severe": bt["severe"]["theta"],
                   "sameQuarter": round(beh["lag"]["same_quarter"], 4), "group_betas": b["group_betas"]},
        "stats": {"filings": len(filings()), "links": sum(not l["customer"].startswith("anon:") for l in all_links),
                  "companies": len({f["supplier"] for f in filings()}),
                  "unmasked": check["found"], "unmask_checked": check["checked"], "unmask_right": check["right"]},
        "unmasked_now": [dict(supplier=l["supplier"], customer=l["customer"], share=l["share"], method=l["method"],
                              quote=l["quote"], url=l["url"]) for l in b["links"] if l["method"] in ("unmasked", "likely")],
        "backtest": {"behaviour": beh, "links": bt["links"], "severe": bt["severe"],
                     "firms": {k: v for k, v in bt["firms"].items() if k != "rows"},
                     "firm_rows": [{k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()} for r in bt["firms"]["rows"]],
                     "tiers": bt["tiers"], "profit": trim(bt["profit"])},
    }
    names = out["names"]
    for r in bt["links"]["points"]:
        names.setdefault(r["supplier"], name(r["supplier"])), names.setdefault(r["customer"], name(r["customer"]))
    for e in bt["tiers"]:
        for r in e["rows"]:
            names.setdefault(r["supplier"], name(r["supplier"]))
        for m in e["middle"]:
            names.setdefault(m, name(m))
    for r in bt["firms"]["rows"]:
        names.setdefault(r["supplier"], name(r["supplier"]))
    (WEB / "data.js").write_text("window.DATA = " + json.dumps(out, separators=(",", ":")) + ";\n")
    print(f"{len(net.ids)} companies, {len(b['links'])} links, {len(b['hidden'])} unnamed customers")


if __name__ == "__main__":
    main(sys.argv[1])
