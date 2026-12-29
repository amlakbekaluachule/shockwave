"""Scenario report export: one self-contained Markdown document.

A saved scenario (``persistence.py``) is an input; a committee needs
an output.  :func:`scenario_report` runs the scenario and renders
everything a reader needs to judge it without opening the code:

* the **inputs** -- every shock, the engine parameters, the horizon,
  and the filings snapshot date the scenario was written against;
* the **headline impact** -- total revenue, operating profit and cash
  changes under the project's headline convention (a company that
  cuts its own orders is not counted among its own victims);
* the **top impacts** -- the firms hit hardest, with their revenue,
  profit and cash changes and synthetic rating migration;
* a **comparison with the base case**, when one is supplied -- the
  locked Apple -20% scenario by default via
  :func:`base_case_scenario` -- as totals side by side and the
  largest per-firm differences, computed with
  ``persistence.diff_results`` rather than re-derived;
* **method notes** -- what the engine is, what the numbers are
  (model estimates from an SEC-filings snapshot) and what they are
  not (forecasts).

The report is a pure function of the network, the financials and the
scenario: same inputs, same document, byte for byte.
"""
from __future__ import annotations

from pathlib import Path

from .advanced import _orders_customers, _totals
from .engine import Params, Shock
from .persistence import Scenario, diff_results, run_scenario

#: The published base case, as a scenario: Apple cuts orders 20% on
#: the 2026-12-26 filings snapshot with the calibrated parameters.
#: Its headline -- five suppliers, -$3.026B revenue, -$1.197B
#: operating profit, Qualcomm -$1.767B -- is pinned by
#: tests/test_base_case.py.
BASE_ASOF = "2026-12-26"
BASE_PARAMS = Params(theta=0.0471, same_quarter=0.9027)


def base_case_scenario() -> Scenario:
    return Scenario(name="Base case: Apple orders -20%",
                    shocks=[Shock("AAPL", -0.20)], params=BASE_PARAMS,
                    horizon=4, asof=BASE_ASOF)


def _usd(x: float) -> str:
    sign = "-" if x < 0 else ""
    a = abs(x)
    if a >= 1e9:
        return f"{sign}${a / 1e9:,.3f}B"
    if a >= 1e6:
        return f"{sign}${a / 1e6:,.1f}M"
    return f"{sign}${a:,.0f}"


def _pct(x: float) -> str:
    return f"{x * 100:+.1f}%"


_METHOD_NOTES = """\
## Method notes

- The engine is a quarterly stock-and-flow model over the supplier
  network named in SEC filings: a customer's order cut reaches its
  suppliers in proportion to the revenue share the supplier reports
  from that customer, inventories adjust at speed theta, and the
  damage is converted to dollars with each firm's own cost
  elasticities. See `shockwave/engine.py`.
- Headline totals exclude any company that cuts its own orders from
  its own victim list, matching the project's published headline.
- All figures are model estimates computed from a filings snapshot;
  they are not forecasts, and they cover only the links suppliers
  chose to name in their filings, which is a subset of the real
  supply web.
- Synthetic credit ratings come from interest-coverage bands
  (Damodaran, large firms); they are an ordinal summary of the
  profit hit, not agency ratings."""


def scenario_report(net, fins: dict[str, dict], scenario: Scenario,
                    base: Scenario | None = None, top_n: int = 10) -> str:
    """Render ``scenario`` as a self-contained Markdown report."""
    result = run_scenario(net, fins, scenario)
    totals = _totals(result, _orders_customers(scenario.shocks))
    p = scenario.params

    lines = [f"# Scenario report: {scenario.name}", ""]
    lines.append(f"Filings snapshot: {scenario.asof or 'not recorded'} · "
                 f"horizon: {scenario.horizon} quarters · "
                 f"firms with financials: {len(result)}")
    lines += ["", "## Inputs", "",
              "| Company | Shock | Kind | Quarters |",
              "|---|---|---|---|"]
    for s in scenario.shocks:
        lines.append(f"| {s.company} | {s.size * 100:+.0f}% | {s.kind} "
                     f"| {s.quarters} |")
    lines += ["",
              f"Engine parameters: theta = {p.theta}, "
              f"same-quarter pass-through = {p.same_quarter}, "
              f"simulation quarters = {p.quarters}, "
              f"propagation {'on' if p.propagate else 'off'}."]

    lines += ["", "## Headline impact", "",
              "| Measure | Change |", "|---|---|",
              f"| Supplier revenue | {_usd(totals['revenue_change'])} |",
              f"| Supplier operating profit | {_usd(totals['ebit_change'])} |",
              f"| Supplier cash | {_usd(totals['cash_change'])} |",
              f"| Suppliers hit (loss over $50K) | {totals['suppliers_hit']} |"]

    lines += ["", "## Top impacts", "",
              "| Firm | Revenue | % of revenue | Operating profit | Cash "
              "| Rating |", "|---|---|---|---|---|---|"]
    ranked = sorted(result.items(),
                    key=lambda kv: -abs(kv[1]["revenue_change"]))[:top_n]
    for k, r in ranked:
        rating = f"{r['rating_base'] or 'n/a'} -> {r['rating_new'] or 'n/a'}"
        lines.append(f"| {k} | {_usd(r['revenue_change'])} "
                     f"| {_pct(r['revenue_change_pct'])} "
                     f"| {_usd(r['ebit_change'])} "
                     f"| {_usd(r['cash_change'])} | {rating} |")

    if base is not None:
        base_result = run_scenario(net, fins, base)
        base_totals = _totals(base_result, _orders_customers(base.shocks))
        lines += ["", f"## Comparison with the base case ({base.name})", "",
                  "| Measure | This scenario | Base case | Difference |",
                  "|---|---|---|---|"]
        for label, field in (("Supplier revenue", "revenue_change"),
                             ("Supplier operating profit", "ebit_change"),
                             ("Supplier cash", "cash_change")):
            lines.append(
                f"| {label} | {_usd(totals[field])} "
                f"| {_usd(base_totals[field])} "
                f"| {_usd(totals[field] - base_totals[field])} |")
        lines += ["", "Largest per-firm differences from the base case:",
                  "", "| Firm | Revenue difference |", "|---|---|"]
        for row in diff_results(base_result, result)[:5]:
            lines.append(f"| {row['ticker']} "
                         f"| {_usd(row['delta_revenue_change'])} |")

    lines += ["", _METHOD_NOTES, ""]
    return "\n".join(lines)


def write_report(net, fins: dict[str, dict], scenario: Scenario,
                 path: str | Path, base: Scenario | None = None,
                 top_n: int = 10) -> Path:
    """Write :func:`scenario_report` to ``path``; returns the path."""
    path = Path(path)
    path.write_text(scenario_report(net, fins, scenario, base=base,
                                    top_n=top_n))
    return path
