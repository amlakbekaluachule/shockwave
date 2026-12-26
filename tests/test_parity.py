"""The website, the Excel model and the Python engine must agree."""
import json
import random
import subprocess
from pathlib import Path

import pytest

from shockwave.engine import Network, Params, Shock, run

ROOT = Path(__file__).parent.parent


def test_browser_engine_matches_python():
    rng, cases = random.Random(3), []
    for _ in range(25):
        n = rng.randint(3, 12)
        W = [[0.0] * n for _ in range(n)]
        for s in range(n):
            for c in rng.sample([x for x in range(n) if x != s], min(2, n - 1)):
                W[s][c] = round(rng.uniform(0, .45), 3)
        ids = [f"C{i}" for i in range(n)]
        fins = {k: dict(revenue=rng.uniform(100, 9000), cogs=rng.uniform(40, 5000), opex=rng.uniform(10, 2000),
                        da=rng.uniform(0, 300), interest=rng.choice([0, rng.uniform(1, 90)]), cash=rng.uniform(0, 900),
                        debt=rng.uniform(0, 3000), receivables=rng.uniform(5, 900), inventory=rng.uniform(5, 900),
                        payables=rng.uniform(5, 900), tax_rate=.21, cogs_beta=rng.uniform(.4, 1), opex_beta=rng.uniform(0, .7))
                for k in ids}
        cases.append(dict(ids=ids, W=W, inv=[rng.uniform(0, 2) for _ in ids], fins=fins,
                          shock=dict(company=rng.choice(ids), size=-rng.uniform(.05, 1), kind=rng.choice(["orders", "demand"]), quarters=rng.randint(1, 8)),
                          theta=rng.uniform(0, .5), same=rng.uniform(.3, 1)))
    js = """
      const {Shockwave} = require(process.argv[1]); const cases = JSON.parse(require('fs').readFileSync(0));
      console.log(JSON.stringify(cases.map(c => { const links = [];
        c.W.forEach((r, s) => r.forEach((w, k) => w && links.push({s, c: k, w})));
        return Shockwave.run({ids: c.ids, inv: c.inv, links}, c.fins, [c.shock], {theta: c.theta, sameQuarter: c.same, quarters: 8}); })))"""
    got = json.loads(subprocess.run(["node", "-e", js, str(ROOT / "web/engine.js")], input=json.dumps(cases),
                                    capture_output=True, text=True, check=True).stdout)
    for c, g in zip(cases, got):
        want = run(Network(c["ids"], c["W"], c["inv"]), c["fins"], [Shock(**c["shock"])], Params(c["theta"], c["same"], 8))
        for k in want:
            for field, v in want[k].items():
                if isinstance(v, (int, float)):
                    assert g[k][field] == pytest.approx(v, rel=1e-8, abs=1e-8), (k, field)
                else:
                    assert g[k][field] == (pytest.approx(v, abs=1e-9) if isinstance(v, (dict, list)) else v), (k, field)


def test_excel_matches_python():
    """Reads the values Excel or LibreOffice last saved in the workbook."""
    openpyxl = pytest.importorskip("openpyxl")
    path = ROOT / "Shockwave_model.xlsx"
    if not path.exists():
        pytest.skip("build the workbook first")
    from shockwave.graph import build, name
    wb = openpyxl.load_workbook(path, data_only=True)
    b, sh = build("2026-12-26"), wb["Shock"]
    p = Params(theta=sh["B5"].value, same_quarter=sh["B6"].value)
    ids = {name(k): k for k in b["net"].ids}
    shocks = [Shock(ids[r[0]], -r[1], "orders", sh["B4"].value) for r in sh.iter_rows(min_row=10, values_only=True) if r[1]]
    want = run(b["net"], b["fins"], shocks, p)
    seen = 0
    for r in wb["Damage"].iter_rows(min_row=5, values_only=True):
        if r[0] in ids:
            w = want[ids[r[0]]]
            assert r[1] * 1e6 == pytest.approx(w["revenue_change"], abs=5)
            assert r[5] * 1e6 == pytest.approx(w["ebit_change"], rel=2e-3, abs=5)
            assert r[10] * 1e6 == pytest.approx(w["cash_change"], rel=2e-3, abs=5)
            assert r[15] == (w["rating_base"] or "n/a") and r[16] == (w["rating_new"] or "n/a")
            seen += 1
    assert seen == len(b["fins"])
