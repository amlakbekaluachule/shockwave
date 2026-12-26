"""Command line for custom Shockwave scenarios.  No download needed.

Examples:
    python -m shockwave.cli --customer AAPL --cut 20
    python -m shockwave.cli --customer AAPL,MSFT --cut 30 --kind demand
    python -m shockwave.cli --customer AAPL --cut 20 --monte-carlo 2000
    python -m shockwave.cli --customer AAPL --sensitivity 5,10,20,30,40
    python -m shockwave.cli --ranking
    python -m shockwave.cli --customer AAPL --cut 20 --json
"""
from __future__ import annotations

import argparse
import json
import sys

from .advanced import monte_carlo, sensitivity, systemic_ranking
from .engine import Params, Shock, run
from .graph import build, name

# The published snapshot; the website and workbook are built from this date.
ASOF = "2026-12-26"
# Calibrated values shipped in web/data.js (see shockwave/calibrate.py).
THETA, SAME_QUARTER = 0.0471, 0.9027


def money(v: float) -> str:
    a = abs(v)
    sign = "-" if v < 0 else ""
    if a >= 9.95e8:
        return f"{sign}${a / 1e9:.1f}B"
    if a >= 9.95e6:
        return f"{sign}${a / 1e6:.0f}M"
    return f"{sign}${a / 1e6:.1f}M"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="shockwave", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--customer", default="AAPL",
                    help="ticker(s) cutting orders, comma-separated for a joint shock")
    ap.add_argument("--cut", type=float, default=20.0, help="size of the cut, percent")
    ap.add_argument("--kind", choices=("orders", "demand"), default="orders")
    ap.add_argument("--quarters", type=int, default=4, help="how long the cut lasts")
    ap.add_argument("--severe", action="store_true",
                    help="companies dump stock fast (theta = 1) instead of the usual pace")
    ap.add_argument("--monte-carlo", type=int, metavar="DRAWS",
                    help="add Monte Carlo percentile bands with this many draws")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--sensitivity", metavar="CUTS",
                    help="comma-separated cut sizes in percent to sweep")
    ap.add_argument("--ranking", action="store_true",
                    help="rank every customer by a standardised shock instead")
    ap.add_argument("--top", type=int, default=12, help="rows to show")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    args = ap.parse_args(argv)

    b = build(ASOF)
    net, fins = b["net"], b["fins"]
    p = Params(theta=1.0 if args.severe else THETA, same_quarter=SAME_QUARTER)

    if args.ranking:
        out = systemic_ranking(net, fins, cut=args.cut / 100, p=p)
        if args.json:
            print(json.dumps(out, indent=2))
            return 0
        print(f"Systemic ranking: every customer cuts orders {args.cut:g}% for a year\n")
        print(f"{'Customer':<28}{'Revenue lost':>13}{'Profit lost':>13}{'Suppliers':>11}{'Leontief $':>13}")
        for r in out["customers"][:args.top]:
            print(f"{name(r['customer']):<28}{money(r['revenue_change']):>13}"
                  f"{money(r['ebit_change']):>13}{r['suppliers_hit']:>11}"
                  f"{money(r['leontief_influence']):>13}")
        print("\nNote: distributors (WT Micro, TD Synnex, Ingram Micro) rank high because")
        print("they buy to resell; a cut there may mean the end customer switched channel.")
        print("\nMost concentrated suppliers (customer HHI):")
        for r in out["suppliers"][:args.top]:
            print(f"  {name(r['supplier']):<26} largest {name(r['largest_customer'])} "
                  f"{r['largest_share']:.0%} of sales, HHI {r['customer_hhi']:.2f}")
        return 0

    customers = [c.strip().upper() for c in args.customer.split(",") if c.strip()]
    unknown = [c for c in customers if c not in net.index]
    if unknown:
        print(f"unknown customer(s): {', '.join(unknown)}", file=sys.stderr)
        print("known customers: " + ", ".join(sorted(
            {net.ids[c] for c in range(len(net.ids)) if net.W[:, c].any()})), file=sys.stderr)
        return 2
    shocks = [Shock(c, -args.cut / 100, args.kind, args.quarters) for c in customers]
    result = run(net, fins, shocks, p)
    rows = sorted(((k, r) for k, r in result.items()
                   if not (args.kind == "orders" and k in customers)
                   and r["revenue_change"] < -5e4),
                  key=lambda kv: kv[1]["revenue_change"])
    out: dict = {
        "scenario": {"customers": customers, "cut_pct": args.cut, "kind": args.kind,
                     "quarters": args.quarters, "severe": args.severe, "asof": ASOF},
        "total": {"revenue_change": sum(r["revenue_change"] for _, r in rows),
                  "ebit_change": sum(r["ebit_change"] for _, r in rows),
                  "suppliers_hit": len(rows)},
        "companies": [{"ticker": k, "name": name(k),
                       **{f: r[f] for f in ("revenue_change", "revenue_change_pct",
                                            "ebit_change", "cash_change",
                                            "rating_base", "rating_new")}}
                      for k, r in rows],
    }
    if args.sensitivity:
        cuts = [float(x) / 100 for x in args.sensitivity.split(",")]
        out["sensitivity"] = sensitivity(net, fins, shocks, p, cuts)
    if args.monte_carlo:
        out["monte_carlo"] = monte_carlo(net, fins, shocks, p,
                                         draws=args.monte_carlo, seed=args.seed)

    if args.json:
        print(json.dumps(out, indent=2))
        return 0

    who = " and ".join(name(c) for c in customers)
    print(f"{who} {'cut orders' if args.kind == 'orders' else 'lose sales'} "
          f"{args.cut:g}% for {args.quarters} quarter(s)"
          f"{' (severe stock dumping)' if args.severe else ''}\n")
    print(f"{len(rows)} suppliers lose {money(-out['total']['revenue_change'])} of revenue "
          f"and {money(-out['total']['ebit_change'])} of operating profit in the first year.\n")
    print(f"{'Company':<28}{'Revenue':>11}{'Of sales':>10}{'Profit':>11}{'Cash':>11}")
    for r in out["companies"][:args.top]:
        print(f"{r['name']:<28}{money(r['revenue_change']):>11}"
              f"{r['revenue_change_pct'] * 100:>9.1f}%{money(r['ebit_change']):>11}"
              f"{money(r['cash_change']):>11}")
    if "sensitivity" in out:
        print("\nSensitivity (total first-year revenue change):")
        for s in out["sensitivity"]:
            print(f"  cut {s['cut']:.0%}: {money(s['revenue_change'])} "
                  f"({s['suppliers_hit']} suppliers hit)")
    if "monte_carlo" in out:
        mc = out["monte_carlo"]["total"]["revenue_change"]
        print(f"\nMonte Carlo ({args.monte_carlo} draws, seed {args.seed}): "
              f"revenue change p5 {money(mc['p5'])}, median {money(mc['p50'])}, "
              f"p95 {money(mc['p95'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
