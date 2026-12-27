// Multi-round contagion in the browser: a port of shockwave/contagion.py.
// Round 1 is the direct effect on the shocked customers' own suppliers;
// round k is what round k-1's victims pass on to *their* suppliers, scaled
// by the damping factor.  The shocked firms' orders are imposed, so they
// do not pass on a second cut of their own.  tests/test_contagion.py
// holds this file to parity with the Python implementation.
(function (root) {
  function buildW(net) {
    const n = net.ids.length, W = Array.from({ length: n }, () => new Array(n).fill(0));
    for (const l of net.links) W[l.s][l.c] = l.w;
    return W;
  }
  const matVec = (W, v) => W.map(row => row.reduce((s, w, j) => s + w * v[j], 0));

  function propagate(net, shocks, damping = 1.0, tol = 1e-12, maxRounds = 200) {
    if (damping < 0 || damping > 1) throw new Error("damping must lie in [0, 1]");
    const n = net.ids.length, W = buildW(net), u = new Array(n).fill(0);
    const hit = {};
    for (const sh of shocks) {
      if (sh.kind && sh.kind !== "orders")
        throw new Error("contagion takes orders shocks only");
      const i = net.ids.indexOf(sh.company);
      hit[i] = Math.min(hit[i] ?? 0, sh.size);
    }
    const shockedIdx = Object.keys(hit).map(Number).sort((a, b) => a - b);
    for (const i of shockedIdx) u[i] = hit[i];
    const mask = new Array(n).fill(1);
    shockedIdx.forEach(i => mask[i] = 0);

    const rounds = [matVec(W, u)];
    let step = rounds[0];
    for (let r = 1; r < maxRounds; r++) {
      step = matVec(W, step.map((v, i) => damping * mask[i] * v));
      if (Math.max(...step.map(Math.abs)) < tol) break;
      rounds.push(step);
    }
    const total = new Array(n).fill(0);
    rounds.forEach(rd => rd.forEach((v, i) => total[i] += v));
    return { rounds, total, shocked: shockedIdx.map(i => net.ids[i]), damping };
  }

  // Annualised dollars per round: a deviation sustained for a year on a
  // firm with revenue R is worth R * deviation.  Shocked firms are
  // excluded from the totals, matching the headline convention.
  function dollarImpact(net, fins, shocks, damping = 1.0) {
    const prop = propagate(net, shocks, damping);
    const revenue = net.ids.map(k => fins[k] ? fins[k].revenue : 0);
    const perRound = prop.rounds.map(rd => rd.reduce((s, v, i) => s + v * revenue[i], 0));
    const shocked = new Set(prop.shocked);
    const companies = [];
    net.ids.forEach((k, i) => {
      if (!fins[k] || shocked.has(k) || Math.abs(prop.total[i]) < 1e-9) return;
      companies.push({
        ticker: k, sales_deviation: prop.total[i], direct_deviation: prop.rounds[0][i],
        revenue_change: prop.total[i] * revenue[i],
        direct_revenue_change: prop.rounds[0][i] * revenue[i],
      });
    });
    companies.sort((a, b) => a.revenue_change - b.revenue_change);
    const total = companies.reduce((s, r) => s + r.revenue_change, 0);
    const direct = companies.reduce((s, r) => s + r.direct_revenue_change, 0);
    return {
      damping, shocked: prop.shocked, rounds: prop.rounds.length, perRound,
      total_revenue_change: total, direct_revenue_change: direct,
      indirect_revenue_change: total - direct,
      second_order_share: total ? 1 - direct / total : 0,
      companies,
    };
  }

  // Firms grouped by the first round that reaches them.
  function tierTable(net, prop) {
    const shocked = new Set(prop.shocked), first = {};
    prop.rounds.forEach((rd, r) => rd.forEach((v, i) => {
      const k = net.ids[i];
      if (!shocked.has(k) && !(k in first) && Math.abs(v) > 1e-12) first[k] = r + 1;
    }));
    const tiers = {};
    for (const k in first) (tiers[first[k]] ||= []).push(k);
    return Object.keys(tiers).sort((a, b) => a - b).map(t => ({
      tier: +t, firms: tiers[t].sort(),
      sales_deviation: tiers[t].reduce((s, k) => s + prop.total[net.ids.indexOf(k)], 0),
    }));
  }

  const api = { propagate, dollarImpact, tierTable };
  if (typeof module !== "undefined") module.exports = { ShockwaveContagion: api };
  else root.ShockwaveContagion = api;
})(typeof window !== "undefined" ? window : globalThis);
