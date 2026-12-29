"""Command line for custom Shockwave scenarios.  No download needed.

Examples:
    python -m shockwave.cli --customer AAPL --cut 20
    python -m shockwave.cli --customer AAPL,MSFT --cut 30 --kind demand
    python -m shockwave.cli --customer AAPL --cut 20 --monte-carlo 2000
    python -m shockwave.cli --customer AAPL --sensitivity 5,10,20,30,40
    python -m shockwave.cli --ranking
    python -m shockwave.cli --customer AAPL --cut 20 --json
    python -m shockwave.cli --customer AAPL --propagation
    python -m shockwave.cli --vulnerability
    python -m shockwave.cli --centrality
    python -m shockwave.cli --customer AAPL,MSFT --joint-tail 500
    python -m shockwave.cli --casebook
    python -m shockwave.cli --customer AAPL --cut 20 --save-scenario apple20.json
    python -m shockwave.cli --load-scenario apple20.json
    python -m shockwave.cli --diff apple20.json apple30.json
"""
from __future__ import annotations

import argparse
import json
import sys

from .advanced import monte_carlo, sensitivity, systemic_ranking
from .casebook import format_casebook
from .centrality import centrality_table
from .contagion import dollar_impact
from .engine import Params, Shock, run
from .graph import build, name
from .persistence import (Scenario, diff_scenarios, load_scenario,
                          run_scenario, save_scenario)
from .scenarios import joint_tail_report
from .vulnerability import rank as vulnerability_rank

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
    ap.add_argument("--propagation", action="store_true",
                    help="show the round-by-round contagion decomposition instead")
    ap.add_argument("--damping", type=float, default=1.0,
                    help="contagion damping for --propagation (0 to 1)")
    ap.add_argument("--vulnerability", action="store_true",
                    help="rank every firm by the composite vulnerability score")
    ap.add_argument("--centrality", action="store_true",
                    help="rank every firm by network centrality instead")
    ap.add_argument("--joint-tail", type=int, metavar="DRAWS",
                    help="joint shock: correlated Monte Carlo tail report")
    ap.add_argument("--rho", type=float, default=0.5,
                    help="copula correlation across customers for --joint-tail")
    ap.add_argument("--casebook", action="store_true",
                    help="print the historical casebook and exit")
    ap.add_argument("--save-scenario", metavar="FILE",
                    help="save the scenario described by the other flags "
                         "to a JSON file and exit")
    ap.add_argument("--scenario-name", metavar="NAME",
                    help="name for --save-scenario (default: derived "
                         "from the customers and cut)")
    ap.add_argument("--load-scenario", metavar="FILE",
                    help="run a scenario saved with --save-scenario")
    ap.add_argument("--diff", nargs=2, metavar="FILE",
                    help="diff two saved scenarios firm by firm")
    ap.add_argument("--top", type=int, default=12, help="rows to show")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    args = ap.parse_args(argv)

    # Validate before building the network: a cut outside [0, 100]
    # percent used to be silently clamped by the engine to a 100%
    # cut (or turned into a boost), and a negative duration sliced
    # the shock onto all but the last quarters.
    if not 0.0 <= args.cut <= 100.0:
        print(f"--cut must lie between 0 and 100 percent, got {args.cut:g}",
              file=sys.stderr)
        return 2
    if args.quarters < 1:
        print(f"--quarters must be at least 1, got {args.quarters}",
              file=sys.stderr)
        return 2
    if args.top < 1:
        print(f"--top must be at least 1, got {args.top}", file=sys.stderr)
        return 2

    if args.casebook:
        print(format_casebook())
        return 0

    b = build(ASOF)
    net, fins = b["net"], b["fins"]
    p = Params(theta=1.0 if args.severe else THETA, same_quarter=SAME_QUARTER)

    if args.diff:
        sa, sb = (load_scenario(f) for f in args.diff)
        out = diff_scenarios(net, fins, sa, sb)
        if args.json:
            print(json.dumps(out, indent=2))
            return 0
        print(f"Scenario diff: {sb.name} minus {sa.name} "
              "(negative = the second scenario hurts more)\n")
        print(f"{'Company':<28}{'Revenue d':>12}{'Profit d':>12}{'Cash d':>12}")
        for r in out["firms"][:args.top]:
            if r["delta_revenue_change"] == 0 and r["delta_ebit_change"] == 0:
                continue
            print(f"{name(r['ticker']):<28}{money(r['delta_revenue_change']):>12}"
                  f"{money(r['delta_ebit_change']):>12}"
                  f"{money(r['delta_cash_change']):>12}")
        t = out["totals"]
        print(f"\nTotal: revenue {money(t['revenue_change'])}, "
              f"profit {money(t['ebit_change'])}, cash {money(t['cash_change'])}")
        return 0

    if args.load_scenario:
        sc = load_scenario(args.load_scenario)
        result = run_scenario(net, fins, sc)
        chose = {s.company for s in sc.shocks if s.kind == "orders"}
        rows = sorted(((k, r) for k, r in result.items() if k not in chose
                       and r["revenue_change"] < -5e4),
                      key=lambda kv: kv[1]["revenue_change"])
        if args.json:
            print(json.dumps({
                "scenario": sc.to_dict(),
                "total": {"revenue_change": sum(r["revenue_change"] for _, r in rows),
                          "ebit_change": sum(r["ebit_change"] for _, r in rows),
                          "suppliers_hit": len(rows)},
                "companies": [{"ticker": k, "name": name(k),
                               "revenue_change": r["revenue_change"],
                               "ebit_change": r["ebit_change"],
                               "cash_change": r["cash_change"]}
                              for k, r in rows]}, indent=2))
            return 0
        print(f"Scenario {sc.name!r} (saved against snapshot {sc.asof})\n")
        print(f"{len(rows)} suppliers lose "
              f"{money(-sum(r['revenue_change'] for _, r in rows))} of revenue "
              f"in the first year.\n")
        print(f"{'Company':<28}{'Revenue':>11}{'Of sales':>10}{'Profit':>11}{'Cash':>11}")
        for k, r in rows[:args.top]:
            print(f"{name(k):<28}{money(r['revenue_change']):>11}"
                  f"{r['revenue_change_pct'] * 100:>9.1f}%"
                  f"{money(r['ebit_change']):>11}{money(r['cash_change']):>11}")
        return 0

    if args.vulnerability:
        rows = vulnerability_rank(net, fins)
        if args.json:
            print(json.dumps(rows, indent=2))
            return 0
        print("Vulnerability: concentration, exposure, operating leverage, liquidity\n")
        print(f"{'#':>3} {'Company':<28}{'Score':>6}{'Concen.':>8}{'Expos.':>7}"
              f"{'Lever.':>7}{'Liquid.':>8}  Largest customer")
        for r in rows[:args.top]:
            print(f"{r['rank']:>3} {name(r['ticker']):<28}{r['score']:>6.2f}"
                  f"{r['concentration']:>8.2f}{r['exposure']:>7.2f}"
                  f"{r['leverage']:>7.2f}{r['liquidity']:>8.2f}  "
                  f"{name(r['largest_customer']) if r['largest_customer'] else '-'} "
                  f"{r['largest_share']:.0%}")
        print(f"\nAll {len(rows)} firms with financials are scored; the full table "
              "is in the Excel model. The score ranks fragility, it is not a "
              "probability of distress.")
        return 0

    if args.centrality:
        rows = centrality_table(net)
        if args.json:
            print(json.dumps(rows, indent=2))
            return 0
        print("Centrality: PageRank follows the money, eigenvector reads the "
              "dense core,\nbetweenness counts the shock paths through a firm\n")
        print(f"{'#':>3} {'Company':<28}{'PageRank':>9}{'Eigenvec.':>10}"
              f"{'Between.':>9}")
        for i, r in enumerate(rows[:args.top], 1):
            print(f"{i:>3} {name(r['ticker']):<28}{r['pagerank']:>9.4f}"
                  f"{r['eigenvector']:>10.3f}{r['betweenness']:>9.4f}")
        print("\nCentrality is reported alongside the vulnerability score, "
              "never blended into it:\nconnected is not the same as fragile.")
        return 0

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

    if args.save_scenario:
        sc_name = args.scenario_name or (
            "-".join(customers) + f"-{args.cut:g}pct-{args.kind}")
        path = save_scenario(Scenario(sc_name, shocks, p, horizon=4, asof=ASOF),
                             args.save_scenario)
        print(f"saved scenario {sc_name!r} to {path}")
        return 0

    if args.propagation:
        if args.kind != "orders":
            print("--propagation decomposes orders shocks; use --kind orders",
                  file=sys.stderr)
            return 2
        out = dollar_impact(net, fins, shocks, damping=args.damping)
        if args.json:
            print(json.dumps(out, indent=2))
            return 0
        who = " and ".join(name(c) for c in customers)
        print(f"Contagion rounds: {who} cut orders {args.cut:g}% "
              f"(damping {args.damping:g})\n")
        print("Revenue deviation by round (annualised):")
        for i, v in enumerate(out["per_round_revenue"], 1):
            print(f"  round {i}: {money(v)}")
        print(f"\nDirect (round 1): {money(out['direct_revenue_change'])}")
        print(f"Second-order and beyond: {money(out['indirect_revenue_change'])} "
              f"({out['second_order_share']:.0%} of the propagated total)")
        print(f"Propagated total: {money(out['total_revenue_change'])}")
        print("\nNote: this is the steady-state pass-through of the named links,")
        print("kept separate from the headline engine result, which adds")
        print("inventory behaviour and timing on the same shares.")
        return 0

    if args.joint_tail:
        if len(customers) < 2:
            print("--joint-tail needs at least two customers", file=sys.stderr)
            return 2
        rep = joint_tail_report(net, fins, shocks, p, draws=args.joint_tail,
                                seed=args.seed, rho=args.rho)
        if args.json:
            print(json.dumps(rep, indent=2))
            return 0
        t = rep["tail"]["revenue_loss"]
        print(f"Joint shock, correlated tail risk ({args.joint_tail} draws, "
              f"rho {args.rho:g}, seed {args.seed})\n")
        print(f"Point estimate: revenue {money(rep['point_estimate']['revenue_change'])}, "
              f"interaction {money(rep['point_estimate']['interaction']['revenue_change'])}")
        print(f"Median draw:     revenue {money(rep['median'])}")
        # tail_metrics states losses as positive numbers; negating
        # them here printed "loss -$7.2B" for a $7.2B loss.
        print(f"VaR 95:          loss {money(t['var95'])}   "
              f"expected shortfall 95: {money(t['es95'])}")
        print(f"VaR 99:          loss {money(t['var99'])}   "
              f"expected shortfall 99: {money(t['es99'])}")
        print(f"Worst draw:      loss {money(t['max'])}")
        return 0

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
