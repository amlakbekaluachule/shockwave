"""Build the Excel model. Every result is a live formula, so changing a blue
cell on the Shock tab reruns the whole thing inside Excel.

Run:  python -m shockwave.excel 2026-12-26 Shockwave_model.xlsx
"""
from __future__ import annotations

import json
import sys

from openpyxl import Workbook
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter as L

from .contagion import dollar_impact
from .edgar import company_facts
from .engine import RATING_BANDS, Shock
from .export import source_quote
from .graph import DATA, build, group, name
from .vulnerability import WEIGHTS, rank as vulnerability_rank

F = "Arial"
BLUE, GREEN, BLACK = "0000FF", "008000", "000000"
HEAD, KEY = PatternFill("solid", fgColor="1240E0"), PatternFill("solid", fgColor="FFFF00")
ZONE = PatternFill("solid", fgColor="EEF2FF")
MM, PCT, X = '$#,##0;($#,##0);"-"', '0.0%;(0.0%);"-"', '0.0"x";(0.0"x");"-"'
MM1 = '$#,##0.0;($#,##0.0);"-"'
TOP = Border(top=Side(style="thin"))


def put(ws, ref, v, fmt=None, color=None, bold=False, fill=None, wrap=False, italic=False):
    c = ws[ref]
    c.value = v
    if color is None:
        color = BLACK if isinstance(v, str) and v.startswith("=") and "!" not in v else \
            GREEN if isinstance(v, str) and v.startswith("=") else BLACK
    c.font = Font(name=F, size=10, color=color, bold=bold, italic=italic)
    if fmt:
        c.number_format = fmt
    if fill:
        c.fill = fill
    if isinstance(v, str) and not ref.startswith("A") and not fmt:
        formula = v.startswith("=")
        c.alignment = Alignment(horizontal="right" if formula else "left", indent=0 if formula else 1, wrap_text=wrap, vertical="top" if wrap else None)
    return c


TEXT_COLUMNS = {"Customer", "Basis", "Year ended", "Words in the filing", "Report", "Why", "Type"}


def header(ws, row, labels, col=1):
    for i, t in enumerate(labels):
        c = ws.cell(row, col + i, t)
        c.font, c.fill = Font(name=F, size=10, bold=True, color="FFFFFF"), HEAD
        c.alignment = Alignment(wrap_text=True, vertical="center", horizontal="left" if i == 0 or t in TEXT_COLUMNS else "right",
                                indent=1 if t in TEXT_COLUMNS and i else 0)


def title(ws, text, sub=None):
    ws.sheet_view.showGridLines = False
    ws["A1"].value, ws["A1"].font = text, Font(name=F, size=16, bold=True)
    if sub:
        ws["A2"].value, ws["A2"].font = sub, Font(name=F, size=10, italic=True, color="555555")


def widths(ws, ws_):
    for i, w in enumerate(ws_, 1):
        ws.column_dimensions[L(i)].width = w


def make(asof: str, path: str):
    b = build(asof)
    bt = json.loads((DATA / "backtest.json").read_text())
    net, fins = b["net"], b["fins"]
    ids = net.ids
    wb = Workbook()
    summ, shock, spread, damage, filed, links = (wb.active, *(wb.create_sheet(t) for t in ("Shock", "Spread", "Damage", "Filings", "Links")))
    summ.title = "Summary"

    # --- Shock: the levers -------------------------------------------------
    title(shock, "Set the shock", "Change the yellow cells. Everything else recalculates.")
    put(shock, "A4", "Quarters the cut lasts (1 to 4)"), put(shock, "B4", 4, "0", BLUE, fill=KEY)
    put(shock, "A5", "Share of an unwanted stock pile cleared each quarter"), put(shock, "B5", round(bt["behaviour"]["theta"]["theta"], 4), PCT, BLUE, fill=KEY)
    put(shock, "C5", f"Measured from {bt['behaviour']['theta']['n']:,} company-quarters. Use 100% for a panic.", italic=True)
    put(shock, "A6", "Share of a cut that suppliers feel in the same quarter"), put(shock, "B6", round(bt["behaviour"]["lag"]["same_quarter"], 4), PCT, BLUE, fill=KEY)
    put(shock, "C6", f"Measured from {bt['behaviour']['lag']['n']:,} supplier-quarters. The rest arrives a quarter later.", italic=True)
    put(shock, "A7", "Tax rate on the change in profit"), put(shock, "B7", .21, PCT, BLUE, fill=KEY), put(shock, "C7", "US federal rate", italic=True)
    header(shock, 9, ["Customer", "Cut in its orders", "Type"])
    buyers = sorted({l["customer"] for l in b["links"]}, key=name)
    cut = {}
    for i, k in enumerate(buyers, 10):
        put(shock, f"A{i}", name(k)), put(shock, f"B{i}", .20 if k == "AAPL" else 0, PCT, BLUE, fill=KEY), put(shock, f"C{i}", group(k))
        cut[k] = f"Shock!$B${i}"
    widths(shock, [50, 18, 70])

    # --- Filings: company data ---------------------------------------------
    title(filed, "Company data from the latest annual report ($ millions)", "Source: SEC company data as first reported. Links go to each report.")
    cols = [("Company", None), ("Year ended", "period"), ("Revenue", "revenue"), ("Cost of sales", "cogs"), ("Overheads", "opex"),
            ("Depreciation & amortization", "da"), ("Interest", "interest"), ("Cash & short-term investments", "cash"), ("Debt", "debt"),
            ("Receivables", "receivables"), ("Inventory", "inventory"), ("Payables", "payables"),
            ("Cost of sales response", "cogs_beta"), ("Overheads response", "opex_beta"), ("Quarters of stock", None), ("Annual report", "url"), ("Filled with a typical ratio", None)]
    header(filed, 4, [c[0] for c in cols])
    frow = {}
    for i, k in enumerate(sorted(fins, key=name), 5):
        frow[k] = i
        put(filed, f"A{i}", name(k), bold=True)
        for j, (_, f) in enumerate(cols[1:], 2):
            if not f:
                continue
            v = fins[k][f]
            ref = f"{L(j)}{i}"
            if f == "url":
                put(filed, ref, "Open", color=BLUE).hyperlink = v
            elif f == "period":
                put(filed, ref, v, color=BLUE)
            elif f.endswith("beta"):
                put(filed, ref, round(v, 4), "0.00", BLUE)
            else:
                put(filed, ref, (v or 0) / 1e6, MM, BLUE)
        put(filed, f"O{i}", f"=IF(D{i}=0,0,4*K{i}/D{i})", "0.00")
        miss = [x for x in b["notes"][k] if x in ("receivables", "inventory", "payables")]
        put(filed, f"Q{i}", ", ".join(miss))
    fend = 4 + len(frow)
    put(filed, f"A{fend + 2}", "Typical quarters of stock (used for customers with no US filings)"), put(filed, f"O{fend + 2}", f"=MEDIAN(O5:O{fend})", "0.00")
    put(filed, f"A{fend + 3}", "“Response” is the % change in a cost for each 1% change in sales, estimated from each company’s own history and blended with the group average.", italic=True)
    filed.freeze_panes = "B5"
    widths(filed, [26, 12] + [12] * 13 + [10, 22])

    # --- Links and Spread --------------------------------------------------
    title(links, "Who sells to whom", "Share of the supplier’s sales, with the words it came from. “Reaches supplier” feeds the Spread tab.")
    header(links, 4, ["Supplier", "Customer", "Share of sales", "Basis", "Year ended", "Words in the filing", "Report",
                      "Reaches supplier Q1", "Q2", "Q3", "Q4"])
    title(spread, "How the cut spreads, quarter by quarter", "1.00 is a normal quarter. Each cell reads its own customers’ cells, so the shock moves down the chain by itself.")
    blocks = [("Sales", 2), ("Orders", 6), ("Stock (quarters)", 10)]
    header(spread, 4, ["Company"] + [f"{t} Q{q}" for t, _ in blocks for q in range(1, 5)] + ["Normal stock"])
    srow = {k: i for i, k in enumerate(sorted(ids, key=name), 5)}
    sold: dict[str, list[int]] = {}
    for i, l in enumerate(sorted(b["links"], key=lambda l: (name(l["supplier"]), -l["share"])), 5):
        s, c = l["supplier"], l["customer"]
        sold.setdefault(s, []).append(i)
        put(links, f"A{i}", name(s), bold=True), put(links, f"B{i}", name(c))
        put(links, f"C{i}", float(net.W[net.index[s], net.index[c]]), PCT, BLUE)
        put(links, f"D{i}", {"tagged": "Stated", "table": "Stated", "sentence": "Stated", "average": "Average", "floor": "At least 10%",
                             "unmasked": "Inferred", "likely": "Probable"}[l["method"]])
        put(links, f"E{i}", l["period"]), put(links, f"F{i}", source_quote(l), wrap=True), put(links, f"G{i}", "Open", color=BLUE)
        links[f"G{i}"].hyperlink = l["url"]
        for q in range(4):
            now = f"Spread!{L(6 + q)}{srow[c]}"
            prev = "1" if q == 0 else f"Spread!{L(5 + q)}{srow[c]}"
            put(links, f"{L(8 + q)}{i}", f"=C{i}*(Shock!$B$6*{now}+(1-Shock!$B$6)*{prev}-1)", '0.0000;(0.0000);"-"')
    widths(links, [24, 24, 11, 14, 12, 80, 9, 12, 10, 10, 10])
    links.freeze_panes = "C5"
    for k, i in srow.items():
        put(spread, f"A{i}", name(k), bold=True)
        put(spread, f"N{i}", f"=Filings!O{frow[k]}" if k in frow else f"=Filings!O{fend + 2}", "0.00")
        for q in range(4):
            s, o, v = f"{L(2 + q)}{i}", f"{L(6 + q)}{i}", f"{L(10 + q)}{i}"
            pv = f"$N{i}" if q == 0 else f"{L(9 + q)}{i}"
            put(spread, s, "=1" + "".join(f"+Links!{L(8 + q)}{r}" for r in sold.get(k, [])), "0.000")
            own = f"MAX(0,{s}+Shock!$B$5*($N{i}*{s}-{pv}))"
            if k in cut:
                on = f"AND({cut[k]}<>0,Shock!$B$4>={q + 1})"
                put(spread, o, f"=IF({on},1-{cut[k]},{own})", "0.000")
                put(spread, v, f"=IF({on},{pv},{pv}+{o}-{s})", "0.000")
            else:
                put(spread, o, f"={own}", "0.000"), put(spread, v, f"={pv}+{o}-{s}", "0.000")
    spread.freeze_panes = "B5"
    widths(spread, [28] + [10] * 13)

    # --- Damage ------------------------------------------------------------
    title(damage, "First-year damage by company ($ millions)", "Change against the last annual report. The interest cover grade uses Damodaran’s bands and is not an agency rating.")
    header(damage, 4, ["Company", "Revenue", "% of sales", "Cost of sales saved", "Overheads saved", "Operating profit", "Margin before", "Margin after",
                       "Tax", "Working capital", "Cash", "Net debt before", "Net debt after", "Interest cover before", "Interest cover after", "Grade before", "Grade after"])
    n = len(frow)
    for i, k in enumerate(sorted(frow, key=name), 5):
        f, s = frow[k], srow[k]
        g = lambda c: f"Filings!{c}{f}"
        put(damage, f"A{i}", name(k), bold=True)
        put(damage, f"B{i}", f"={g('C')}/4*(SUM(Spread!B{s}:E{s})-4)", MM1)
        put(damage, f"C{i}", f"=B{i}/{g('C')}", PCT)
        put(damage, f"D{i}", f"=-{g('D')}*{g('M')}*C{i}", MM1), put(damage, f"E{i}", f"=-{g('E')}*{g('N')}*C{i}", MM1)
        put(damage, f"F{i}", f"=B{i}+D{i}+E{i}", MM1)
        put(damage, f"G{i}", f"=({g('C')}-{g('D')}-{g('E')})/{g('C')}", PCT)
        put(damage, f"H{i}", f"=({g('C')}-{g('D')}-{g('E')}+F{i})/({g('C')}+B{i})", PCT)
        put(damage, f"I{i}", f"=-Shock!$B$7*F{i}", MM1)
        bought = f"IF({cut[k]}<>0,Spread!E{s},Spread!I{s})" if k in cut else f"Spread!I{s}"
        put(damage, f"J{i}", f"=-{g('J')}*(Spread!E{s}-1)-IF(Spread!N{s}=0,0,{g('K')}*(Spread!M{s}/Spread!N{s}-1))+{g('L')}*({bought}-1)", MM1)
        put(damage, f"K{i}", f"=F{i}+I{i}+J{i}", MM1)
        put(damage, f"L{i}", f"={g('I')}-{g('H')}", MM), put(damage, f"M{i}", f"=L{i}-K{i}", MM)
        put(damage, f"N{i}", f'=IF({g("G")}=0,"n/a",({g("C")}-{g("D")}-{g("E")})/{g("G")})', X)
        put(damage, f"O{i}", f'=IF({g("G")}=0,"n/a",({g("C")}-{g("D")}-{g("E")}+F{i})/{g("G")})', X)
        for a, c in (("P", "N"), ("Q", "O")):
            put(damage, f"{a}{i}", f'=IF(ISNUMBER({c}{i}),LOOKUP({c}{i},$S$5:$S${4 + len(RATING_BANDS)},$T$5:$T${4 + len(RATING_BANDS)}),"n/a")')
    end = 4 + n
    put(damage, f"A{end + 1}", "Total", bold=True)
    for c in "BDEFIJK":
        put(damage, f"{c}{end + 1}", f"=SUM({c}5:{c}{end})", MM1, bold=True).border = TOP
    header(damage, 4, ["Cover at least", "Grade"], 19)
    for i, (lo, r) in enumerate(reversed(RATING_BANDS), 5):
        put(damage, f"S{i}", -1e9 if lo == float("-inf") else lo, '0.00;"below";0.00', BLUE), put(damage, f"T{i}", r, color=BLUE)
    damage.conditional_formatting.add(f"B5:B{end}", CellIsRule(operator="lessThan", formula=["-0.05"], font=Font(name=F, color="C00000", bold=True)))
    damage.freeze_panes = "B5"
    widths(damage, [26] + [12] * 16 + [3, 12, 8])

    cases = cirrus(wb, srow["CRUS"], frow["CRUS"])

    # --- Propagation: the contagion rounds for the Shock tab's default ----
    prop = wb.create_sheet("Propagation")
    title(prop, "How the shock spreads, round by round ($ millions)",
          "Steady-state pass-through of the named links for the default shock (Apple cuts orders 20%). "
          "Round 1 is the direct suppliers; each later round is what the previous round's victims pass on. "
          "Computed snapshot from shockwave/contagion.py -- the Damage tab remains the headline model.")
    impact = dollar_impact(net, fins, [Shock("AAPL", -0.20)])
    header(prop, 4, ["Round", "Revenue change", "What it is"])
    round_notes = {1: "Direct suppliers of the shocked customer",
                   2: "Suppliers of those suppliers"}
    for i, v in enumerate(impact["per_round_revenue"], 5):
        put(prop, f"A{i}", f"Round {i - 4}")
        put(prop, f"B{i}", v / 1e6, MM1)
        put(prop, f"C{i}", round_notes.get(i - 4, "Further out along the named links"))
    last_round = 4 + len(impact["per_round_revenue"])
    put(prop, f"A{last_round + 1}", "Direct (round 1)", bold=True)
    put(prop, f"B{last_round + 1}", impact["direct_revenue_change"] / 1e6, MM1, bold=True)
    put(prop, f"A{last_round + 2}", "Second-order and beyond", bold=True)
    put(prop, f"B{last_round + 2}", impact["indirect_revenue_change"] / 1e6, MM1, bold=True)
    put(prop, f"A{last_round + 3}", "Propagated total", bold=True)
    put(prop, f"B{last_round + 3}", f"=SUM(B5:B{last_round})", MM1, bold=True)
    put(prop, f"A{last_round + 4}",
        f"Second-order share of the propagated total: {impact['second_order_share']:.1%}. "
        "Damping 1.0: firms pass a sales loss on as an equal orders loss. "
        "This is a lower bound -- links below the SEC naming threshold are missing.", italic=True)
    header(prop, last_round + 6, ["Company", "Sales change", "Direct round", "Revenue change", "Direct part"])
    first_co = last_round + 7
    for i, r in enumerate(impact["companies"], first_co):
        put(prop, f"A{i}", name(r["ticker"]), bold=True)
        put(prop, f"B{i}", r["sales_deviation"], PCT)
        put(prop, f"C{i}", r["direct_deviation"], PCT)
        put(prop, f"D{i}", r["revenue_change"] / 1e6, MM1)
        put(prop, f"E{i}", r["direct_revenue_change"] / 1e6, MM1)
    put(prop, f"A{first_co + len(impact['companies'])}", "Total", bold=True)
    put(prop, f"D{first_co + len(impact['companies'])}",
        f"=SUM(D{first_co}:D{first_co + len(impact['companies']) - 1})", MM1, bold=True)
    widths(prop, [34, 16, 14, 16, 16])

    # --- Vulnerability: the composite fragility ranking -------------------
    vuln = wb.create_sheet("Vulnerability")
    title(vuln, "Vulnerability ranking (before anyone cuts)",
          "Composite of customer concentration (HHI), named-customer exposure, operating leverage and "
          "liquidity, weighted 35/25/20/20. The score column is a live formula over the four components. "
          "A ranking of fragility, not a probability of distress. Computed by shockwave/vulnerability.py.")
    header(vuln, 4, ["Rank", "Company", "Score", "Concentration", "Exposure", "Leverage", "Liquidity",
                     "Largest customer", "Largest share"])
    for i, r in enumerate(vulnerability_rank(net, fins), 5):
        put(vuln, f"A{i}", r["rank"])
        put(vuln, f"B{i}", name(r["ticker"]), bold=True)
        put(vuln, f"C{i}", "=" + "+".join(
            f"{WEIGHTS[k]}*{L(4 + j)}{i}" for j, k in enumerate(
                ("concentration", "exposure", "leverage", "liquidity"))), "0.00")
        for j, k in enumerate(("concentration", "exposure", "leverage", "liquidity")):
            put(vuln, f"{L(4 + j)}{i}", round(r[k], 4), "0.00")
        put(vuln, f"H{i}", name(r["largest_customer"]) if r["largest_customer"] else "-")
        put(vuln, f"I{i}", r["largest_share"], PCT)
    vuln.freeze_panes = "C5"
    widths(vuln, [6, 26, 8, 14, 10, 10, 10, 24, 13])

    # --- Summary -----------------------------------------------------------
    title(summ, "Shockwave: what a customer’s cut does to its suppliers", f"US filings available on {asof}. $ millions. Research project, not investment advice.")
    put(summ, "A4", "Shock now set", bold=True)
    put(summ, "B4", f'=IF(SUMPRODUCT(--(Shock!B10:B{9 + len(buyers)}<>0))=1,INDEX(Shock!A10:A{9 + len(buyers)},MATCH(MAX(Shock!B10:B{9 + len(buyers)}),Shock!B10:B{9 + len(buyers)},0))&" cuts orders by "&TEXT(MAX(Shock!B10:B{9 + len(buyers)}),"0%")&" for "&Shock!B4&" quarters",SUMPRODUCT(--(Shock!B10:B{9 + len(buyers)}<>0))&" customers cut orders")', bold=True)
    summ["B4"].alignment = Alignment(horizontal="left")
    rng = lambda c: f"Damage!${c}$5:${c}${end}"
    for i, (t, fm, ft) in enumerate([
        ("Suppliers losing revenue", f'=COUNTIF({rng("B")},"<-0.05")', "0"), ("Revenue lost", f"=-Damage!B{end + 1}", MM),
        ("Operating profit lost", f"=-Damage!F{end + 1}", MM), ("Cash lost", f"=-Damage!K{end + 1}", MM)], 5):
        put(summ, f"A{i}", t), put(summ, f"B{i}", fm, ft, bold=True)
        summ[f"B{i}"].alignment = Alignment(horizontal="left")
    header(summ, 11, ["Biggest dollar losses", "Revenue", "% of sales", "Operating profit", "Cash", "Grade before", "Grade after"])
    for i in range(1, 9):
        r = 11 + i
        pos = f"MATCH(SMALL({rng('B')},{i}),{rng('B')},0)"
        has = f"SMALL({rng('B')},{i})<-0.05"
        for c, src, ft in (("A", "A", None), ("B", "B", MM), ("C", "C", PCT), ("D", "F", MM), ("E", "K", MM), ("F", "P", None), ("G", "Q", None)):
            put(summ, f"{c}{r}", f'=IF({has},INDEX({rng(src)},{pos}),"")', ft, bold=c == "A")
    put(summ, "A21", "Cirrus Logic value per share", bold=True)
    header(summ, 22, ["", "No shock", "With the shock", "Change"])
    put(summ, "A23", "Discounted cash flow value")
    put(summ, "B23", f"='Cirrus base'!{cases['base']}", "$#,##0.00"), put(summ, "C23", f"='Cirrus shock'!{cases['shock']}", "$#,##0.00"), put(summ, "D23", "=C23/B23-1", PCT)
    put(summ, "A24", "Share price, 24 December 2026"), put(summ, "B24", "='Cirrus inputs'!B28", "$#,##0.00")
    put(summ, "A26", "How to read this file", bold=True)
    for i, t in enumerate(["Shock: choose who cuts and by how much. Yellow cells are yours to change.",
                           "Spread: carries the cut from company to company for four quarters.",
                           "Damage: turns lost sales into profit, cash, debt and an interest cover grade.",
                           "Filings and Links: every input, with a link to the report it came from.",
                           "Cirrus tabs: history, a five-year three-statement forecast with and without the shock, and a DCF.",
                           "Propagation and Vulnerability tabs: how far the shock travels round by round, and who is fragile before anyone cuts.",
                           "Blue text is an input. Black is a formula. Green pulls from another tab."], 27):
        put(summ, f"A{i}", t)
    a = bt["firms"]["after_split"]
    put(summ, "A34", "How far to trust it", bold=True)
    put(summ, "A35", f"In {a['n']} yearly tests since 2019 the average miss on a supplier’s sales growth was {a['mae_model'] * 100:.1f} points, against {a['mae_market'] * 100:.1f} for following the industry and {a['mae_zero'] * 100:.1f} for assuming no change.")
    widths(summ, [38, 34, 15, 16, 12, 13, 13])
    for ws in wb:
        ws.sheet_properties.tabColor = "1240E0" if ws.title in ("Summary", "Shock") else "A9B1C6"
        ws.page_setup.orientation, ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = "landscape", 1, 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
    wb.save(path)


def cirrus(wb, s, f) -> dict:
    """Three statements and a DCF for the most exposed company."""
    g = company_facts(772406)["facts"]["us-gaap"]
    ends = ["2024-03-30", "2025-03-29", "2026-03-28"]

    def get(tag, e, scale=1e6):
        rows = [r for u in g[tag]["units"].values() for r in u if r["end"] == e and r["form"] == "10-K"
                and ("start" not in r or int(e[:4]) * 12 + int(e[5:7]) - int(r["start"][:4]) * 12 - int(r["start"][5:7]) >= 11)]
        return min(rows, key=lambda r: r["filed"])["val"] / scale

    ws = wb.create_sheet("Cirrus inputs")
    title(ws, "Cirrus Logic: history and assumptions ($ millions)", "Fiscal years end in late March. History is from the company’s 10-K filings (SEC company data).")
    header(ws, 4, ["History", "FY2024", "FY2025", "FY2026"])
    hist = [("Revenue", "RevenueFromContractWithCustomerExcludingAssessedTax"), ("Cost of sales", "CostOfGoodsAndServicesSold"),
            ("Overheads", "OperatingExpenses"), ("Interest and other income", None), ("Income tax", "IncomeTaxExpenseBenefit"), ("Net income", "NetIncomeLoss"),
            ("Depreciation & amortization", "DepreciationDepletionAndAmortization"), ("Share-based pay", "ShareBasedCompensation"),
            ("Capital spending", "PaymentsToAcquirePropertyPlantAndEquipment"), ("Share buybacks", "PaymentsForRepurchaseOfCommonStock"),
            ("Cash from operations", "NetCashProvidedByUsedInOperatingActivities")]
    for i, (t, tag) in enumerate(hist, 5):
        put(ws, f"A{i}", t)
        for c, e in zip("BCD", ends):
            v = get(tag, e) if tag else get("IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest", e) - get("OperatingIncomeLoss", e)
            put(ws, f"{c}{i}", v, MM1, BLUE)
    put(ws, "A16", "Operating margin", italic=True), put(ws, "A17", "Revenue growth", italic=True)
    for c in "BCD":
        put(ws, f"{c}16", f"=({c}5-{c}6-{c}7)/{c}5", PCT)
    put(ws, "C17", "=C5/B5-1", PCT), put(ws, "D17", "=D5/C5-1", PCT)
    put(ws, "A18", "Check: income statement adds up", italic=True)
    for c in "BCD":
        put(ws, f"{c}18", f"=ROUND({c}5-{c}6-{c}7+{c}8-{c}9-{c}10,1)", '0.0;-0.0;"OK"')

    header(ws, 20, ["Assumptions", "Value", "Why"])
    e = ends[2]
    ni, basic, dil = get("NetIncomeLoss", e), get("EarningsPerShareBasic", e, 1), get("EarningsPerShareDiluted", e, 1)
    A = [("Tax rate", .17, PCT, "FY2026 rate was 16.6%"), ("Capital spending, % of sales", .02, PCT, "FY2024 to FY2026 ranged from 0.7% to 2.1%"),
         ("Depreciation & amortization, % of sales", .022, PCT, "2.6% in FY2026, easing because recent spending was low"),
         ("Share-based pay, % of sales", .041, PCT, "4.1% in FY2026. Counted as a real cost in the DCF"),
         ("Yearly buybacks ($m)", 280, MM, "FY2026 level"), ("Interest earned on opening cash", .035, PCT, "About what FY2026 earned"),
         ("Discount rate", .10, PCT, "Judgement. A higher rate reflects relying on one customer"),
         ("Share price", 108.96, "$#,##0.00", "Close on 24 December 2026, gngresearch.com. Update before use"),
         ("Long-run growth", .03, PCT, "Judgement, near long-run nominal growth"),
         ("Diluted shares (m)", get("CommonStockSharesOutstanding", e) + ni / dil - ni / basic, "0.0", "Shares at 28 March 2026 plus FY2026 dilution"),
         ("Share of lost sales that never returns", .5, PCT, "Judgement. 0% means Apple’s orders fully recover after a year"),
         ("Years from balance sheet to price date", .74, "0.00", "28 March to 24 December 2026")]
    for i, (t, v, ft, why) in enumerate(A, 21):
        put(ws, f"A{i}", t), put(ws, f"B{i}", v, ft, BLUE, fill=KEY), put(ws, f"C{i}", why, italic=True)
    header(ws, 34, ["Base sales growth", "FY2027", "FY2028", "FY2029", "FY2030", "FY2031"])
    put(ws, "A35", "Growth on the year before"), put(ws, "G35", "Judgement. Sales grew 5.3% in the first half of FY2027 (June and September 10-Qs)", italic=True)
    for c, v in zip("BCDEF", (.05, .04, .04, .03, .03)):
        put(ws, f"{c}35", v, PCT, BLUE, fill=KEY)
    header(ws, 37, ["Balance sheet, 28 March 2026", "$m"])
    cash, ar, inv = get("CashAndCashEquivalentsAtCarryingValue", e), get("AccountsReceivableNetCurrent", e), get("InventoryNet", e)
    ppe, gw = get("PropertyPlantAndEquipmentNet", e), get("Goodwill", e)
    sec = sum(get(t, e) for t in SECURITIES if t in g and any(r["end"] == e for u in g[t]["units"].values() for r in u))
    eq = sum(get(t, e) for t in ("CommonStockValue", "AdditionalPaidInCapitalCommonStock", "RetainedEarningsAccumulatedDeficit", "AccumulatedOtherComprehensiveIncomeLossNetOfTax"))
    ap, liab = get("AccountsPayableCurrent", e), get("LiabilitiesCurrent", e) + get("LiabilitiesNoncurrent", e)
    for i, (t, v) in enumerate([("Cash", cash), ("Marketable securities", sec), ("Receivables", ar), ("Inventory", inv), ("Property and equipment", ppe),
                                ("Goodwill", gw), ("Other assets", get("Assets", e) - cash - sec - ar - inv - ppe - gw), ("Total assets", None),
                                ("Payables", ap), ("Other liabilities", liab - ap), ("Shareholders’ equity", eq), ("Total liabilities and equity", None)], 38):
        put(ws, f"A{i}", t)
        if v is not None:
            put(ws, f"B{i}", v, MM1, BLUE)
    put(ws, "B45", "=SUM(B38:B44)", MM1, bold=True), put(ws, "B49", "=SUM(B46:B48)", MM1, bold=True)
    put(ws, "A50", "Check: balances", italic=True), put(ws, "B50", "=ROUND(B45-B49,2)", '0.00;-0.00;"OK"')
    widths(ws, [44, 14, 14, 14, 14, 14])
    I = "'Cirrus inputs'!"
    cell = {}
    for case in ("base", "shock"):
        w = wb.create_sheet(f"Cirrus {case}")
        title(w, "Cirrus Logic forecast: " + ("no shock" if case == "base" else "with the shock on the Shock tab"), "$ millions. Fiscal years end in late March.")
        header(w, 4, ["", "FY2026 actual", "FY2027", "FY2028", "FY2029", "FY2030", "FY2031"])
        rows = ["Sales gap to base", "Revenue", "Cost of sales", "Overheads", "Operating profit", "Operating margin", "Interest income", "Pre-tax profit", "Tax", "Net income", None,
                "Cash", "Marketable securities", "Receivables", "Inventory", "Property and equipment", "Goodwill and other assets", "Total assets",
                "Payables", "Other liabilities", "Shareholders’ equity", "Total liabilities and equity", "Check: balances", None,
                "Net income", "Depreciation & amortization", "Share-based pay", "Change in receivables", "Change in inventory", "Change in payables", "Cash from operations",
                "Capital spending", "Share buybacks", "Change in cash"]
        for i, t in enumerate(rows, 5):
            if t:
                put(w, f"A{i}", t, bold=t in ("Revenue", "Operating profit", "Net income", "Total assets", "Total liabilities and equity", "Cash from operations", "Change in cash"))
        put(w, "B6", f"={I}D5", MM1), put(w, "B7", f"={I}D6", MM1), put(w, "B8", f"={I}D7", MM1), put(w, "B11", f"={I}D8", MM1), put(w, "B13", f"={I}D9", MM1)
        for r, src in ((16, "B38"), (17, "B39"), (18, "B40"), (19, "B41"), (20, "B42"), (23, "B46"), (24, "B47"), (25, "B48")):
            put(w, f"B{r}", f"={I}{src}", MM1)
        put(w, "B21", f"={I}B43+{I}B44", MM1)
        for j in range(5):
            c, p = L(3 + j), L(2 + j)
            basec = f"'Cirrus base'!{c}"
            if case == "base":
                put(w, f"{c}5", 0, PCT)
                put(w, f"{c}6", f"={p}6*(1+{I}{L(2 + j)}35)", MM1)
                put(w, f"{c}7", f"={c}6*$B7/$B6", MM1), put(w, f"{c}8", f"={c}6*$B8/$B6", MM1)
                put(w, f"{c}18", f"={c}6*$B18/$B6", MM1), put(w, f"{c}19", f"={c}7*$B19/$B7", MM1), put(w, f"{c}23", f"={c}7*$B23/$B7", MM1)
            else:
                put(w, f"{c}5", f"=SUM(Spread!B{s}:E{s})/4-1" if j == 0 else f"=$C5*{I}$B$31", PCT)
                put(w, f"{c}6", f"={basec}6*(1+{c}5)", MM1)
                put(w, f"{c}7", f"={basec}7*(1+Filings!$M${f}*{c}5)", MM1), put(w, f"{c}8", f"={basec}8*(1+Filings!$N${f}*{c}5)", MM1)
                put(w, f"{c}18", f"={basec}18*{c}6/{basec}6", MM1), put(w, f"{c}23", f"={basec}23*{c}7/{basec}7", MM1)
                put(w, f"{c}19", f"={basec}19*Spread!M{s}/Spread!N{s}" if j == 0 else f"={basec}19*{c}7/{basec}7", MM1)
            put(w, f"{c}11", f"=({p}16+{p}17)*{I}$B$26", MM1), put(w, f"{c}13", f"={c}12*{I}$B$21", MM1)
            put(w, f"{c}16", f"={p}16+{c}38", MM1), put(w, f"{c}17", f"={p}17", MM1)
            put(w, f"{c}20", f"={p}20-{c}36-{c}30", MM1), put(w, f"{c}21", f"={p}21", MM1), put(w, f"{c}24", f"={p}24", MM1)
            put(w, f"{c}25", f"={p}25+{c}14+{c}31+{c}37", MM1)
            put(w, f"{c}29", f"={c}14", MM1), put(w, f"{c}30", f"={c}6*{I}$B$23", MM1), put(w, f"{c}31", f"={c}6*{I}$B$24", MM1)
            put(w, f"{c}32", f"={p}18-{c}18", MM1), put(w, f"{c}33", f"={p}19-{c}19", MM1), put(w, f"{c}34", f"={c}23-{p}23", MM1)
            put(w, f"{c}35", f"=SUM({c}29:{c}34)", MM1, bold=True).border = TOP
            put(w, f"{c}36", f"=-{c}6*{I}$B$22", MM1), put(w, f"{c}37", f"=-{I}$B$25", MM1)
            put(w, f"{c}38", f"={c}35+{c}36+{c}37", MM1, bold=True).border = TOP
        for c in "BCDEFG":
            put(w, f"{c}9", f"={c}6-{c}7-{c}8", MM1, bold=True).border = TOP
            put(w, f"{c}10", f"={c}9/{c}6", PCT), put(w, f"{c}12", f"={c}9+{c}11", MM1)
            put(w, f"{c}14", f"={c}12-{c}13", MM1, bold=True).border = TOP
            put(w, f"{c}22", f"=SUM({c}16:{c}21)", MM1, bold=True).border = TOP
            put(w, f"{c}26", f"=SUM({c}23:{c}25)", MM1, bold=True).border = TOP
            put(w, f"{c}27", f"=ROUND({c}22-{c}26,2)", '0.00;-0.00;"OK"')
        header(w, 41, ["Discounted cash flow", "", "FY2027", "FY2028", "FY2029", "FY2030", "FY2031"])
        for r, t in ((42, "Operating profit after tax"), (43, "Depreciation less capital spending"), (44, "Working capital"), (45, "Free cash flow"), (46, "Discount factor"), (47, "Present value")):
            put(w, f"A{r}", t, bold=r == 45)
        for j in range(5):
            c = L(3 + j)
            put(w, f"{c}42", f"={c}9*(1-{I}$B$21)", MM1), put(w, f"{c}43", f"={c}30+{c}36", MM1), put(w, f"{c}44", f"=SUM({c}32:{c}34)", MM1)
            put(w, f"{c}45", f"=SUM({c}42:{c}44)", MM1, bold=True).border = TOP
            put(w, f"{c}46", f"=1/(1+{I}$B$27)^{j + 1}", "0.000"), put(w, f"{c}47", f"={c}45*{c}46", MM1)
        for r, t, fm, ft in ((49, "Value of five years’ cash flow", "=SUM(C47:G47)", MM), (50, "Value after FY2031", f"=G45*(1+{I}B29)/({I}B27-{I}B29)*G46", MM),
                             (51, "Business value at 28 March 2026", "=B49+B50", MM), (52, "Plus cash and securities", "=B16+B17", MM), (53, "Equity value at 28 March 2026", "=B51+B52", MM),
                             (54, "Value per share, rolled to price date", f"=B53/{I}B30*(1+{I}B27)^{I}B32", "$#,##0.00"), (55, "Against the share price", f"=B54/{I}B28-1", PCT),
                             (56, "Share of value after FY2031", "=B50/B51", PCT)):
            put(w, f"A{r}", t, bold=r == 54), put(w, f"B{r}", fm, ft, bold=r == 54)
        put(w, "A58", "Value per share at other rates", bold=True)
        header(w, 59, ["Discount rate down, long-run growth across", "", "", "", "", ""])
        for j, v in enumerate((.02, .025, .03, .035, .04)):
            put(w, f"{L(2 + j)}60", v, PCT, BLUE)
        for i, v in enumerate((.08, .09, .10, .11, .12), 61):
            put(w, f"A{i}", v, PCT, BLUE)
            w[f"A{i}"].alignment = Alignment(horizontal="right")
            for j in range(5):
                c = L(2 + j)
                pv = "+".join(f"${L(3 + k)}$45/(1+$A{i})^{k + 1}" for k in range(5))
                put(w, f"{c}{i}", f"=({pv}+$G$45*(1+{c}$60)/($A{i}-{c}$60)/(1+$A{i})^5+$B$52)/{I}$B$30*(1+$A{i})^{I}$B$32", "$#,##0.00")
        w.freeze_panes = "B5"
        widths(w, [44, 14, 13, 13, 13, 13, 13])
        cell[case] = "B54"
    return cell


SECURITIES = ("MarketableSecuritiesCurrent", "MarketableSecuritiesNoncurrent", "AvailableForSaleSecuritiesDebtSecuritiesCurrent",
              "AvailableForSaleSecuritiesDebtSecuritiesNoncurrent", "DebtSecuritiesAvailableForSaleExcludingAccruedInterestCurrent",
              "DebtSecuritiesAvailableForSaleExcludingAccruedInterestNoncurrent")

if __name__ == "__main__":
    make(sys.argv[1], sys.argv[2])
