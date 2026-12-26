// Advanced analytics in the browser: sensitivity sweeps, Monte Carlo
// percentile bands and a systemic-risk ranking.  A port of
// shockwave/advanced.py -- including the same seeded PRNG (mulberry32 +
// Box-Muller) and the same draw order, so both draw the same sequence and
// tests/test_advanced.py can hold them to parity.  Additive only: the base
// engine in engine.js is untouched.
(function (root) {
  const S = typeof module !== "undefined" ? require("./engine.js").Shockwave : root.Shockwave;

  class Rng {
    constructor(seed = 7) { this.state = seed >>> 0; this.spare = null; }
    uniform() {
      this.state = (this.state + 0x6D2B79F5) >>> 0;
      let t = this.state;
      t = Math.imul(t ^ (t >>> 15), t | 1) >>> 0;
      t ^= (t + Math.imul(t ^ (t >>> 7), t | 61)) >>> 0;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    }
    normal(mu = 0, sd = 1) {
      if (sd === 0) return mu;
      if (this.spare !== null) { const z = this.spare; this.spare = null; return mu + sd * z; }
      const u = Math.max(this.uniform(), 1e-12), v = this.uniform();
      const r = Math.sqrt(-2 * Math.log(u));
      this.spare = r * Math.sin(2 * Math.PI * v);
      return mu + sd * r * Math.cos(2 * Math.PI * v);
    }
  }

  const clip = (x, lo, hi) => Math.min(hi, Math.max(lo, x));
  const ordersCustomers = shocks => new Set(shocks.filter(s => s.kind === "orders").map(s => s.company));

  function totals(result, exclude) {
    let revenue = 0, ebit = 0, cash = 0, hit = 0;
    for (const k in result) {
      if (exclude.has(k)) continue;
      revenue += result[k].revenue_change;
      ebit += result[k].ebit_change;
      cash += result[k].cash_change;
      if (result[k].revenue_change < -5e4) hit++;
    }
    return { revenue_change: revenue, ebit_change: ebit, cash_change: cash, suppliers_hit: hit };
  }

  function sensitivity(net, fins, shocks, p, cuts = [.05, .10, .15, .20, .25, .30, .40], horizon = 4) {
    const exclude = ordersCustomers(shocks);
    return cuts.map(cut => {
      const scaled = shocks.map(s => ({ ...s, size: s.size < 0 ? -Math.abs(cut) : Math.abs(cut) }));
      return { cut, ...totals(S.run(net, fins, scaled, p, horizon), exclude) };
    });
  }

  // numpy.percentile's default linear interpolation.
  function percentile(sorted, q) {
    const pos = (sorted.length - 1) * q, lo = Math.floor(pos), hi = Math.ceil(pos);
    return sorted[lo] + (sorted[hi] - sorted[lo]) * (pos - lo);
  }
  function band(values) {
    const a = [...values].sort((x, y) => x - y);
    return {
      p5: percentile(a, .05), p25: percentile(a, .25), p50: percentile(a, .50),
      p75: percentile(a, .75), p95: percentile(a, .95),
      mean: a.reduce((s, v) => s + v, 0) / a.length,
    };
  }

  function monteCarlo(net, fins, shocks, p, opts = {}) {
    const { draws = 1000, seed = 7, cutSd = .20, passThroughSd = .09,
            thetaSd = .02, betaSd = .10, horizon = 4 } = opts;
    if (draws < 1) throw new Error("draws must be at least 1");
    const rng = new Rng(seed), exclude = ordersCustomers(shocks), keys = Object.keys(fins).sort();
    const rev = {}, ebit = {}, totRev = [], totEbit = [], totCash = [];
    keys.forEach(k => { rev[k] = []; ebit[k] = []; });

    for (let d = 0; d < draws; d++) {
      const scale = Math.max(0, rng.normal(1, passThroughSd));
      const links = net.links.map(l => ({ ...l, w: l.w * scale }));
      const rowTotal = {};
      links.forEach(l => rowTotal[l.s] = (rowTotal[l.s] || 0) + l.w);
      links.forEach(l => { if (rowTotal[l.s] > 1) l.w /= rowTotal[l.s]; });
      const drawShocks = shocks.map(s => ({ ...s, size: s.size * Math.max(0, rng.normal(1, cutSd)) }));
      const drawP = { ...p, theta: clip(rng.normal(p.theta, thetaSd), 0, 1) };
      const drawFins = {};
      for (const k of keys) {  // sorted: draw order must match shockwave/advanced.py
        drawFins[k] = { ...fins[k],
          cogs_beta: clip(rng.normal(fins[k].cogs_beta, betaSd), 0, 1.2),
          opex_beta: clip(rng.normal(fins[k].opex_beta, betaSd), 0, 1) };
      }
      const result = S.run({ ...net, links }, drawFins, drawShocks, drawP, horizon);
      const t = totals(result, exclude);
      totRev.push(t.revenue_change); totEbit.push(t.ebit_change); totCash.push(t.cash_change);
      for (const k of keys) { rev[k].push(result[k].revenue_change); ebit[k].push(result[k].ebit_change); }
    }
    const companies = {};
    for (const k of keys) companies[k] = { revenue_change: band(rev[k]), ebit_change: band(ebit[k]) };
    return {
      draws, seed,
      assumptions: { cut_sd: cutSd, pass_through_sd: passThroughSd, theta_sd: thetaSd, beta_sd: betaSd },
      total: { revenue_change: band(totRev), ebit_change: band(totEbit), cash_change: band(totCash) },
      companies,
    };
  }

  // (I - W)^-1 by Gauss-Jordan with partial pivoting.
  function leontief(net) {
    const n = net.ids.length, a = [];
    for (let i = 0; i < n; i++) {
      a.push(new Array(2 * n).fill(0));
      a[i][i] = 1; a[i][n + i] = 1;
    }
    for (const l of net.links) a[l.s][l.c] -= l.w;
    for (let col = 0; col < n; col++) {
      let pivot = col;
      for (let r = col + 1; r < n; r++) if (Math.abs(a[r][col]) > Math.abs(a[pivot][col])) pivot = r;
      [a[col], a[pivot]] = [a[pivot], a[col]];
      const d = a[col][col];
      for (let j = 0; j < 2 * n; j++) a[col][j] /= d;
      for (let r = 0; r < n; r++) {
        if (r === col || a[r][col] === 0) continue;
        const f = a[r][col];
        for (let j = 0; j < 2 * n; j++) a[r][j] -= f * a[col][j];
      }
    }
    return a.map(row => row.slice(n));
  }

  function systemicRanking(net, fins, cut = .20, p, horizon = 4) {
    const L = leontief(net), n = net.ids.length;
    const revenue = net.ids.map(k => fins[k] ? fins[k].revenue : 0);
    const W = Array.from({ length: n }, () => new Array(n).fill(0));
    net.links.forEach(l => W[l.s][l.c] = l.w);
    const customers = [...new Set(net.links.map(l => net.ids[l.c]))].sort();
    const rows = customers.map(c => {
      const result = S.run(net, fins, [{ company: c, size: -Math.abs(cut), kind: "orders", quarters: 4 }], p, horizon);
      const losses = net.ids.map(k => result[k] ? Math.max(0, -result[k].revenue_change) : 0);
      const total = losses.reduce((s, v) => s + v, 0), j = net.ids.indexOf(c);
      return {
        customer: c,
        revenue_at_risk: W.reduce((s, row, i) => s + row[j] * revenue[i], 0),
        revenue_change: -total,
        ebit_change: Object.keys(result).filter(k => k !== c).reduce((s, k) => s + result[k].ebit_change, 0),
        suppliers_hit: losses.filter(v => v > 5e4).length,
        damage_hhi: total > 0 ? losses.reduce((s, v) => s + (v / total) ** 2, 0) : 0,
        leontief_influence: L.reduce((s, row, i) => s + row[j] * revenue[i], 0) - revenue[j],
      };
    }).sort((a, b) => a.revenue_change - b.revenue_change);

    const suppliers = [];
    net.ids.forEach((k, s) => {
      if (!fins[k] || !W[s].some(v => v > 0)) return;
      const j = W[s].indexOf(Math.max(...W[s]));
      suppliers.push({
        supplier: k, largest_customer: net.ids[j], largest_share: W[s][j],
        customer_hhi: W[s].reduce((sum, v) => sum + v * v, 0),
        named_share: W[s].reduce((sum, v) => sum + v, 0),
      });
    });
    suppliers.sort((a, b) => b.customer_hhi - a.customer_hhi);
    return { cut, customers: rows, suppliers };
  }

  const api = { Rng, sensitivity, monteCarlo, leontief, systemicRanking };
  if (typeof module !== "undefined") module.exports = { ShockwaveAdvanced: api };
  else root.ShockwaveAdvanced = api;
})(typeof window !== "undefined" ? window : globalThis);
