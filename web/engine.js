// The shock engine in the browser. A line-by-line port of shockwave/engine.py;
// tests/test_parity.py runs both on the same inputs and compares every number.
(function (root) {
  const BANDS = [[8.5, "AAA"], [6.5, "AA"], [5.5, "A+"], [4.25, "A"], [3, "A-"], [2.5, "BBB"], [2.25, "BB+"],
    [2, "BB"], [1.75, "B+"], [1.5, "B"], [1.25, "B-"], [0.8, "CCC"], [0.65, "CC"], [0.2, "C"], [-Infinity, "D"]];
  const rating = (ebit, interest) => interest > 0 ? BANDS.findIndex(b => ebit / interest >= b[0]) : null;

  // net: {ids, inv: quarters of stock per id, links: [{s, c, w}] as indexes}
  // shocks: [{company, size, kind: "orders" | "demand", quarters}]
  function simulate(net, shocks, p) {
    const n = net.ids.length, T = p.quarters, at = k => net.ids.indexOf(k);
    const fill = v => Array.from({ length: T }, () => new Array(n).fill(v));
    const unmapped = new Array(n).fill(1);
    for (const l of net.links) unmapped[l.s] -= l.w;
    const demand = fill(1), forced = fill(null), hit = new Set();
    for (const sh of shocks) {
      const i = at(sh.company), level = Math.max(0, 1 + sh.size);
      hit.add(i);
      for (let t = 0; t < Math.min(sh.quarters, T); t++) {
        if (sh.kind === "orders") forced[t][i] = forced[t][i] === null ? level : Math.min(forced[t][i], level);
        else demand[t][i] *= level;
      }
    }
    const sales = [], orders = [], inventory = [], felt = [];
    let prevO = new Array(n).fill(1), prevI = net.inv.slice();
    for (let t = 0; t < T; t++) {
      let o = prevO.slice(), s, f, k = 0;
      for (; k < 500; k++) {
        f = o.map((v, i) => p.propagate === false && !hit.has(i) ? 1 : p.sameQuarter * v + (1 - p.sameQuarter) * prevO[i]);
        s = unmapped.slice();
        for (const l of net.links) s[l.s] += l.w * f[l.c];
        s = s.map((v, i) => v * demand[t][i]);
        const next = s.map((v, i) => forced[t][i] !== null ? forced[t][i]
          : Math.max(0, v + p.theta * (net.inv[i] * v - prevI[i])));
        const gap = Math.max(...next.map((v, i) => Math.abs(v - o[i])));
        o = next;
        if (gap < 1e-12) break;
      }
      if (k === 500) throw new Error("the network did not settle");
      const inv = prevI.map((v, i) => forced[t][i] !== null ? v : v + o[i] - s[i]);
      sales.push(s); orders.push(o); inventory.push(inv); felt.push(f);
      prevO = o; prevI = inv;
    }
    return { sales, orders, inventory, felt };
  }

  function financials(f, sales, orders, inv, invQ, horizon = 4) {
    const h = Math.min(horizon, sales.length), yrs = h / 4;
    const ds = sales.slice(0, h).reduce((a, v) => a + v - 1, 0);
    const dRev = f.revenue / 4 * ds, dCogs = f.cogs / 4 * f.cogs_beta * ds, dOpex = f.opex / 4 * f.opex_beta * ds;
    const dEbit = dRev - dCogs - dOpex, tax = -f.tax_rate * dEbit;
    const dAr = f.receivables * (sales[h - 1] - 1);
    const dInv = invQ > 0 ? f.inventory * (inv[h - 1] / invQ - 1) : 0;
    const dAp = f.payables * (orders[h - 1] - 1);
    const dCash = dEbit + tax - dAr - dInv + dAp;
    const rev0 = f.revenue * yrs, ebit0 = (f.revenue - f.cogs - f.opex) * yrs, rev1 = rev0 + dRev, ebit1 = ebit0 + dEbit;
    const ebitda0 = ebit0 + (f.da || 0) * yrs, ebitda1 = ebitda0 + dEbit, interest = (f.interest || 0) * yrs;
    const nd0 = (f.debt || 0) - (f.cash || 0), nd1 = nd0 - dCash;
    const r0 = rating(ebit0, interest), r1 = rating(ebit1, interest);
    return {
      revenue_base: rev0, revenue_change: dRev, revenue_change_pct: rev0 ? dRev / rev0 : 0,
      cogs_change: dCogs, opex_change: dOpex,
      gross_margin_base: rev0 ? (rev0 - f.cogs * yrs) / rev0 : null, gross_margin_new: rev1 ? (rev1 - f.cogs * yrs - dCogs) / rev1 : null,
      ebit_base: ebit0, ebit_change: dEbit, op_margin_base: rev0 ? ebit0 / rev0 : null, op_margin_new: rev1 ? ebit1 / rev1 : null,
      ebitda_base: ebitda0, ebitda_new: ebitda1, cash_change: dCash, working_capital: -dAr - dInv + dAp,
      net_debt_base: nd0, net_debt_new: nd1,
      leverage_base: ebitda0 > 0 ? nd0 / ebitda0 * yrs : null, leverage_new: ebitda1 > 0 ? nd1 / ebitda1 * yrs : null,
      coverage_base: interest ? ebit0 / interest : null, coverage_new: interest ? ebit1 / interest : null,
      rating_base: r0 === null ? null : BANDS[r0][1], rating_new: r1 === null ? null : BANDS[r1][1],
      notches: r0 === null ? 0 : r1 - r0,
    };
  }

  function run(net, fins, shocks, p, horizon = 4) {
    const a = simulate(net, shocks, p), d = simulate(net, shocks, { ...p, propagate: false }), out = {};
    const chose = new Set(shocks.filter(s => s.kind === "orders").map(s => s.company));
    const col = (m, i) => m.map(r => r[i]);
    for (const k in fins) {
      const i = net.ids.indexOf(k), f = fins[k], h = Math.min(horizon, p.quarters);
      const r = financials(f, col(a.sales, i), col(chose.has(k) ? a.sales : a.orders, i), col(a.inventory, i), net.inv[i], h);
      r.direct_change = f.revenue / 4 * col(d.sales, i).slice(0, h).reduce((x, v) => x + v - 1, 0);
      r.indirect_change = r.revenue_change - r.direct_change;
      r.sales_path = col(a.sales, i);
      r.by_customer = {};
      for (const l of net.links) if (l.s === i) {
        const v = l.w * col(a.felt, l.c).slice(0, h).reduce((x, q) => x + q - 1, 0) / h;
        if (Math.abs(v) > 1e-12) r.by_customer[net.ids[l.c]] = v;
      }
      out[k] = r;
    }
    return out;
  }
  root.Shockwave = { simulate, financials, run, BANDS };
})(typeof module !== "undefined" ? module.exports : window);
