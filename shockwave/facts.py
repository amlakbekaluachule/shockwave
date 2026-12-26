"""Annual and quarterly financials from the SEC's structured company data.

Everything keeps the date it was first filed, so a backtest can ask "what did
investors know on this day?" and never see a later restatement.
"""
from __future__ import annotations

from datetime import date

from .edgar import company_facts

FLOWS = {
    "revenue": ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet",
                "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueGoodsNet", "SalesRevenueServicesNet"],
    "cogs": ["CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold",
             "CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization",
             "CostOfGoodsSoldExcludingAmortizationOfAcquiredIntangibleAssets"],
    "gross_profit": ["GrossProfit"],
    "op_income": ["OperatingIncomeLoss"],
    "impairment": ["GoodwillImpairmentLoss", "GoodwillAndIntangibleAssetImpairment"],
    "da": ["DepreciationDepletionAndAmortization", "DepreciationAmortizationAndAccretionNet",
           "DepreciationAndAmortization", "OtherDepreciationAndAmortization"],
    "depreciation": ["Depreciation"],
    "amortization": ["AmortizationOfIntangibleAssets"],
    "rnd": ["ResearchAndDevelopmentExpense",
            "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost"],
    "sga": ["SellingGeneralAndAdministrativeExpense"],
    "interest": ["InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt", "InterestPaidNet", "InterestPaid"],
    "ocf": ["NetCashProvidedByUsedInOperatingActivities",
            "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets", "PaymentsForCapitalImprovements"],
}
STOCKS = {
    "cash_only": ["CashAndCashEquivalentsAtCarryingValue",
                  "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"],
    "st_investments": ["ShortTermInvestments", "MarketableSecuritiesCurrent", "AvailableForSaleSecuritiesCurrent",
                       "AvailableForSaleSecuritiesDebtSecuritiesCurrent", "DebtSecuritiesAvailableForSaleExcludingAccruedInterestCurrent"],
    "lt_debt": ["LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations", "ConvertibleNotesPayableNoncurrent",
                "ConvertibleLongTermNotesPayable", "SeniorLongTermNotes", "LongTermNotesPayable"],
    "st_debt": ["DebtCurrent", "LongTermDebtCurrent", "LongTermDebtAndCapitalLeaseObligationsCurrent",
                "ConvertibleNotesPayableCurrent", "ConvertibleDebtCurrent"],
    "borrowings": ["ShortTermBorrowings", "CommercialPaper"],
    "debt_total": ["LongTermDebt", "DebtAndCapitalLeaseObligations", "DebtInstrumentCarryingAmount"],
    "receivables": ["AccountsReceivableNetCurrent", "ReceivablesNetCurrent", "AccountsAndOtherReceivablesNetCurrent", "AccountsNotesAndLoansReceivableNetCurrent"],
    "inventory": ["InventoryNet", "InventoryNetOfAllowancesCustomerAdvancesAndProgressBillings"],
    "payables": ["AccountsPayableCurrent", "AccountsPayableTradeCurrent", "AccountsPayableAndAccruedLiabilitiesCurrent"],
    "assets": ["Assets"],
}


TOTALS = {"revenue", "cogs"}


def _days(a: str, b: str) -> int:
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def _series(facts: dict, tags: list[str], lo: int | None, hi: int | None, asof: str, total: bool = False) -> dict[str, tuple]:
    """end date -> (value, filed, start). The first filing of a number wins.

    Companies switch tags over time, so several are tried for each period.
    """
    out: dict[str, tuple] = {}
    gaap = facts["facts"].get("us-gaap", {})
    for tag in tags:
        got: dict[str, tuple] = {}
        for unit, rows in gaap.get(tag, {}).get("units", {}).items():
            if unit != "USD":
                continue
            for r in rows:
                if r["filed"] > asof or not r["form"].startswith("10-"):
                    continue
                if lo is not None and ("start" not in r or not lo <= _days(r["start"], r["end"]) <= hi):
                    continue
                old = got.get(r["end"])
                if old is None or r["filed"] < old[1]:
                    got[r["end"]] = (r["val"], r["filed"], r.get("start"))
        for k, v in got.items():
            # A newer tag may only carry a year as a later comparative, so the
            # earliest filing wins and tag order only breaks ties.
            # For totals, the larger of two same-day figures is the total and
            # the smaller is a part of it (product sales inside all sales).
            if k not in out or v[1] < out[k][1] or (total and v[1] == out[k][1] and v[0] > out[k][0]):
                out[k] = v
    return out


def annual(cik: int, asof: str = "9999-12-31") -> list[dict]:
    """One row per fiscal year, oldest first, using only filings up to `asof`."""
    facts = company_facts(cik)
    flows = {k: _series(facts, t, 340, 385, asof, k in TOTALS) for k, t in FLOWS.items()}
    stocks = {k: _series(facts, t, None, None, asof) for k, t in STOCKS.items()}
    rows = []
    for end, (rev, filed, _) in sorted(flows["revenue"].items()):
        if not rev or rev <= 0:
            continue
        g = {k: s[end][0] if end in s else None for k, s in {**flows, **stocks}.items()}
        if g["gross_profit"] is not None and (g["cogs"] is None or abs(rev - g["cogs"] - g["gross_profit"]) > .01 * rev):
            g["cogs"] = rev - g["gross_profit"]
        op = g["op_income"]
        row = {"end": end, "filed": filed, **{k: g[k] for k in ("revenue", "cogs", "ocf", "capex", "receivables", "inventory", "payables", "assets", "interest")}}
        pieces = [x for x in (g["depreciation"], g["amortization"]) if x is not None]
        row["da"] = max([x for x in (g["da"], sum(pieces) if pieces else None) if x is not None], default=None)
        if op is None and g["cogs"] is not None and g["rnd"] is not None and g["sga"] is not None:
            # A few companies publish no operating income line, so rebuild it.
            op = rev - g["cogs"] - g["rnd"] - g["sga"]
        row["op_income"] = op + (g["impairment"] or 0) if op is not None else None
        row["opex"] = rev - g["cogs"] - row["op_income"] if None not in (g["cogs"], op) else None
        row["cash"] = (g["cash_only"] or 0) + (g["st_investments"] or 0) if g["cash_only"] is not None else None
        parts = [g[k] for k in ("lt_debt", "st_debt", "borrowings") if g[k] is not None]
        row["debt"] = max(sum(parts), g["debt_total"] or 0) if parts or g["debt_total"] else 0.0
        rows.append(row)
    # A restated comparative can create two year-ends a few days apart: keep the first.
    clean = []
    for r in rows:
        if clean and _days(clean[-1]["end"], r["end"]) < 300:
            continue
        clean.append(r)
    return clean


def quarterly(cik: int, field: str = "revenue", asof: str = "9999-12-31") -> dict[str, float]:
    """Quarter-end -> value. Fourth quarters are the year minus nine months."""
    facts = company_facts(cik)
    if field in STOCKS:
        return {k: v[0] for k, v in sorted(_series(facts, STOCKS[field], None, None, asof).items())}
    tags = FLOWS[field]
    q = {k: v[0] for k, v in _series(facts, tags, 80, 100, asof, field in TOTALS).items()}
    nine = _series(facts, tags, 260, 285, asof, field in TOTALS)
    for end, (val, _, start) in _series(facts, tags, 340, 385, asof, field in TOTALS).items():
        if end not in q:
            for e9, (v9, _, s9) in nine.items():
                if s9 == start and 80 <= _days(e9, end) <= 105:
                    q[end] = val - v9
    out = dict(sorted(q.items()))
    if field == "revenue" and out:
        # Filers occasionally tag thousands as millions; such a figure is unusable.
        typical = sorted(out.values())[len(out) // 2]
        out = {k: v for k, v in out.items() if v < 50 * typical}
    if field == "cogs":  # fill gaps from revenue less gross profit
        rev, gp = quarterly(cik, "revenue", asof), quarterly(cik, "gross_profit", asof)
        for k in rev:
            if k in gp and k not in out:
                out[k] = rev[k] - gp[k]
    return dict(sorted(out.items()))
