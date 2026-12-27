{
const D = window.DATA, S = window.Shockwave, A = window.ShockwaveAdvanced, C = window.ShockwaveContagion, $ = id => document.getElementById(id);
const esc = s => String(s).replace(/[&<>"']/g, c => "&#" + c.charCodeAt(0) + ";");
const nm = k => D.names[k] || k;
const money = (v, sign = false) => {
  const a = Math.abs(v), s = v < 0 ? "−" : sign && v > 0 ? "+" : "";
  return s + (a >= 9.95e9 ? "$" + (a / 1e9).toFixed(0) + "B" : a >= 9.995e8 ? "$" + (a / 1e9).toFixed(1) + "B" : a >= 9.95e6 ? "$" + (a / 1e6).toFixed(0) + "M" : "$" + (a / 1e6).toFixed(1) + "M");
};
const pct = (v, d = 1) => (v < 0 ? "−" : "") + Math.abs(v * 100).toFixed(d) + "%";
const net = { ids: D.ids, inv: D.inv, links: D.links };
const B = D.backtest, CI = [B.links.low, B.links.high];

// Range: filings that give a range of shares, times the measured spread in how
// fully a customer's cut has reached its suppliers.
const scaled = side => {
  const links = D.links.map(l => ({ ...l, w: Math.min(.98, l.w * CI[side] * (side ? l.high : l.low) / ((l.low + l.high) / 2)) }));
  const tot = {};
  links.forEach(l => tot[l.s] = (tot[l.s] || 0) + l.w);
  links.forEach(l => { if (tot[l.s] > 1) l.w /= tot[l.s]; });
  return { ...net, links };
};
const NETS = [scaled(0), scaled(1)];

const PRESETS = [
  { t: "Apple cuts orders 20%", c: ["AAPL"], size: 20 },
  { t: "Cloud giants cut AI spending 30%", c: ["MSFT", "GOOGL", "AMZN", "ORCL", "META"], size: 30 },
  { t: "Samsung, TSMC and SK Hynix cut 40%", c: ["SAMSUNG", "TSMC", "SKHYNIX"], size: 40 },
  { t: "Lam and Applied cut orders 25%", c: ["LRCX", "AMAT"], size: 25 },
  { t: "Nvidia cuts orders 30%", c: ["NVDA"], size: 30 },
];
const buyers = [...new Set(D.links.map(l => D.ids[l.c]))].sort((a, b) => nm(a).localeCompare(nm(b)));
$("who").innerHTML = buyers.map(k => `<option value="${k}">${esc(nm(k))}</option>`).join("") + '<option value="group" hidden></option>';
const st = { cos: ["AAPL"], sel: null, q: 8, res: null };

function solve() {
  const size = -Math.min(100, Math.max(1, +$("size").value || 0)) / 100, kind = $("kind").value, quarters = +$("len").value;
  const shocks = st.cos.map(company => ({ company, size, kind, quarters }));
  const p = { theta: D.params[$("mood").value], sameQuarter: D.params.sameQuarter, quarters: 8 };
  const mid = S.run(net, D.fins, shocks, p), [lo, hi] = NETS.map(n => S.run(n, D.fins, shocks, p));
  const rows = Object.keys(mid).filter(k => !(kind === "orders" && st.cos.includes(k)) && mid[k].revenue_change < -5e4)
    .map(k => ({ k, ...mid[k], lo: lo[k].revenue_change, hi: hi[k].revenue_change })).sort((a, b) => a.revenue_change - b.revenue_change);
  st.res = { rows, size, kind, quarters, shocks, p, paths: S.simulate(net, shocks, p) };
  if (!rows.some(r => r.k === st.sel)) st.sel = [...rows].sort((a, b) => a.revenue_change_pct - b.revenue_change_pct)[0]?.k || null;
}

const list = a => a.length < 2 ? a.join("") : a.slice(0, -1).join(", ") + " and " + a[a.length - 1];
const lenText = () => ({ 1: "one quarter", 2: "two quarters", 4: "a year", 8: "two years" })[st.res.quarters];
const shockText = () => {
  const r = st.res, many = st.cos.length > 1;
  return `${list(st.cos.map(nm))} ${r.kind === "orders" ? (many ? "cut their orders" : "cuts its orders") : (many ? "lose sales of" : "loses sales of")} ${r.kind === "orders" ? "by " : ""}${pct(-r.size, 0)} for ${lenText()}`;
};

function headline() {
  const r = st.res.rows;
  if (!r.length) {
    $("headline").textContent = "No supplier in this data names that customer clearly enough to trace the damage.";
    $("keyfigures").innerHTML = "";
    return;
  }
  const total = r.reduce((a, x) => a + x.revenue_change, 0), worst = [...r].sort((a, b) => a.revenue_change_pct - b.revenue_change_pct)[0];
  const profit = r.reduce((a, x) => a + x.ebit_change, 0), biggest = r[0];
  $("headline").textContent = `${r.length === 1 ? "One supplier loses" : r.length + " suppliers lose"} ${money(-total)} of revenue in the first year. ` +
    (r.length > 1 ? `${nm(worst.k)} is hit hardest, losing ${pct(-worst.revenue_change_pct)} of its sales.` : `${nm(worst.k)} loses ${pct(-worst.revenue_change_pct)} of its sales.`);
  $("keyfigures").innerHTML =
    `<div><dd class="neg">${money(total)}</dd><dt>Revenue lost, year one</dt></div>` +
    `<div><dd class="neg">${money(profit)}</dd><dt>Operating profit lost</dt></div>` +
    `<div><dd>${r.length}</dd><dt>${r.length === 1 ? "Supplier" : "Suppliers"} hit<span class="kf-sub">Largest: ${esc(nm(biggest.k))}, ${money(biggest.revenue_change)}</span></dt></div>` +
    `<div><dd class="neg">${pct(worst.revenue_change_pct)}</dd><dt>Hardest hit<span class="kf-sub">${esc(nm(worst.k))}, share of its sales</span></dt></div>`;
}

// Columns are steps away from the shocked company; circle area is dollars lost.
function map() {
  const svg = $("map"), W = svg.clientWidth, H = svg.clientHeight, rows = st.res.rows, ix = k => D.ids.indexOf(k);
  const tier = {}; st.cos.forEach(k => tier[k] = 0);
  const live = new Set([...st.cos, ...rows.map(r => r.k)]);
  for (let pass = 0; pass < 6; pass++) for (const l of D.links) {
    const s = D.ids[l.s], c = D.ids[l.c];
    if (live.has(s) && c in tier && !st.cos.includes(s)) tier[s] = Math.max(tier[s] || 0, tier[c] + 1);
  }
  const cols = [];
  st.cos.forEach(k => (cols[0] ||= []).push({ k }));
  rows.forEach(r => { if (!st.cos.includes(r.k)) (cols[tier[r.k] || 1] ||= []).push(r); });
  const used = cols.filter(Boolean), pos = {}, narrow = W < 560, x0 = narrow ? 48 : 90, step = (W - x0 - (narrow ? 122 : 190)) / Math.max(1, used.length - 1);
  const top = Math.max(...rows.map(r => -r.revenue_change), 1), t = st.q;
  const frac = k => t === 0 ? 0 : st.res.paths.sales[t - 1][ix(k)] - 1;
  used.forEach((c, i) => {
    const mx = Math.min(44, H / c.length / 2.3);
    c.sort((a, b) => (a.revenue_change || 0) - (b.revenue_change || 0));
    c.forEach((r, j) => pos[r.k] = { x: used.length === 1 ? x0 : x0 + i * step, y: H * (j + .5) / c.length, r: i === 0 ? Math.min(narrow ? 30 : 46, H / c.length / 2.5) : Math.max(6, mx * Math.sqrt(-r.revenue_change / top)), row: r, tier: i });
  });
  const heat = v => `color-mix(in oklab, var(--red) ${Math.round(Math.min(1, -v / .2) * 78 + 12)}%, #ffffff)`;
  const edges = D.links.filter(l => pos[D.ids[l.s]] && pos[D.ids[l.c]] && !st.cos.includes(D.ids[l.s])).map(l => {
    const a = pos[D.ids[l.c]], b = pos[D.ids[l.s]], m = (a.x + b.x) / 2, on = t > 0 && Math.abs(st.res.paths.orders[t - 1][l.c] - 1) > 1e-4;
    return `<path d="M${a.x} ${a.y}C${m} ${a.y} ${m} ${b.y} ${b.x} ${b.y}" fill="none" stroke="${on ? "var(--red)" : "var(--line)"}" stroke-opacity="${on ? .45 : .8}" stroke-width="${Math.max(1, l.w * 16)}"/>`;
  }).join("");
  const nodes = Object.entries(pos).map(([k, p]) => {
    if (p.tier === 0) {
      const o = t ? st.res.paths.orders[t - 1][ix(k)] - 1 : 0;
      return `<g><circle cx="${p.x}" cy="${p.y}" r="${p.r}" fill="var(--ink)"/><text x="${p.x}" y="${p.y + p.r + 19}" text-anchor="middle" style="font-weight:600">${esc(nm(k))}</text><text class="sub" x="${p.x}" y="${p.y + p.r + 36}" text-anchor="middle">orders ${pct(o, 0)}</text></g>`;
    }
    const v = frac(k), right = p.x + p.r + 10;
    return `<g tabindex="0" role="button" data-k="${k}" aria-label="${esc(nm(k))}, sales ${pct(v)}"><circle cx="${p.x}" cy="${p.y}" r="${Math.max(p.r, 14)}" fill="transparent"/><circle cx="${p.x}" cy="${p.y}" r="${p.r}" fill="${v < -1e-4 ? heat(v) : "var(--track)"}" stroke="${k === st.sel ? "var(--ink)" : "#ffffff"}" stroke-width="${k === st.sel ? 2.5 : 1.5}"/><text x="${right}" y="${p.y - 1}">${esc(nm(k))}</text><text class="sub" x="${right}" y="${p.y + 16}">sales ${pct(v)}</text></g>`;
  }).join("");
  const tiers = used.map((c, i) => {
    const x = pos[c[0].k].x, label = i === 0 ? (st.cos.length > 1 ? "Customers" : "Customer") : i === 1 ? "Direct suppliers" : "Further out";
    return `<text class="tier" x="${i === 0 ? x : x + 4}" y="16" text-anchor="${i === 0 ? "middle" : "start"}">${label}</text>`;
  }).join("");
  svg.innerHTML = tiers + edges + nodes;
  $("qo").textContent = t ? `Quarter ${t} of 8` : "Before the shock";
}

function table() {
  $("losers").tBodies[0].innerHTML = st.res.rows.map(r => `<tr data-k="${r.k}" aria-selected="${r.k === st.sel}"><td><button type="button">${esc(nm(r.k))}</button></td><td class="neg">${money(r.revenue_change)}</td><td>${money(r.lo)} to ${money(r.hi)}</td><td>${pct(r.revenue_change_pct)}</td><td>${pct(r.op_margin_base)} to ${pct(r.op_margin_new)}</td><td>${money(r.ebit_change)}</td><td>${money(r.cash_change, true)}</td><td>${r.rating_base ? (r.rating_base === r.rating_new ? r.rating_base + ", unchanged" : r.rating_base + " to " + r.rating_new) : "No interest reported"}</td></tr>`).join("");
  label($("losers"));
  $("losers-note").textContent = "The range covers doubt about the average effect of a customer’s cut. A single company can land well outside it. The interest cover grade turns operating profit divided by interest into a letter using Damodaran’s published bands. It is not an agency rating, and it ignores cash in the bank.";
}
const label = t => { const h = [...t.tHead.rows[0].cells].map(c => c.textContent); for (const r of t.tBodies[0].rows) [...r.cells].forEach((c, i) => c.dataset.l = h[i]); };
const METHOD = { tagged: "Machine-readable tag in the filing", table: "Customer table in the filing", sentence: "Stated in the filing", average: "Filing names the customers and gives a combined or unlabelled figure, so this is an average", floor: "Filing says only “more than 10%”, so 10% is used", unmasked: "Worked out from matching prior-year figures", likely: "Probably this customer, from one matching rounded figure" };

function detail() {
  const r = st.res.rows.find(x => x.k === st.sel), el = $("detail");
  if (!r) return el.innerHTML = "<h3>Nothing to show</h3><p class=\"note\">No supplier is reached by this shock. Try a larger customer.</p>";
  const f = D.fins[r.k], big = Math.max(-r.revenue_change, 1), i = D.ids.indexOf(r.k);
  const bar = (t, v, c) => `<div class="bar ${c}"><span>${t}</span><span class="track"><i style="width:${Math.min(100, Math.abs(v) / big * 100)}%"></i></span><b>${money(v, true)}</b></div>`;
  const hid = D.hidden.filter(h => h.s === r.k), hs = hid.reduce((a, h) => a + h.w, 0);
  const ls = D.links.filter(l => l.s === i && Object.hasOwn(r.by_customer, D.ids[l.c]));
  el.innerHTML = `<h3>${esc(nm(r.k))}</h3><p class="note">${esc(D.groups[r.k])}. Sales of ${money(f.revenue)} in the year to ${f.period}.</p>
  <p class="detail-actions"><button type="button" class="btn btn-quiet btn-small" data-watch="${r.k}">Watch ${esc(nm(r.k))}</button></p>
  <div class="rows">${bar("Lost revenue", r.revenue_change, "red")}${bar("Lower cost of sales", -r.cogs_change, "blue")}${bar("Lower overheads", -r.opex_change, "blue")}${bar("Operating profit", r.ebit_change, "red")}${bar("Cash after tax", r.cash_change, "red")}</div>
  <p>Each 1% drop in sales has cut its cost of sales by about ${f.cogs_beta.toFixed(2)}% and overheads by ${f.opex_beta.toFixed(2)}%, so profit falls faster than revenue.</p>
  ${ls.map(l => `<p style="margin-bottom:6px"><b>${pct(l.w, l.w * 100 % 1 ? 1 : 0)} of sales come from ${esc(nm(D.ids[l.c]))}.</b> ${METHOD[l.method]}.</p><blockquote>${esc(l.quote)}</blockquote><p class="note"><a href="${esc(l.url)}" target="_blank" rel="noopener">Open the annual report</a>, year to ${l.period}</p>`).join("")}
  ${hid.length ? `<p class="note">Another ${pct(hs, 0)} of sales come from large customers the filing does not name. If one of them is also cutting, the damage is bigger than shown.</p>` : ""}`;
}

function memo() {
  const { rows } = st.res, el = $("memo");
  if (!rows.length) return el.innerHTML = "<p>Set a shock that reaches at least one supplier.</p>";
  const tot = k => rows.reduce((a, r) => a + r[k], 0), byPct = [...rows].sort((a, b) => a.revenue_change_pct - b.revenue_change_pct);
  const w = byPct[0], big = rows[0], fw = D.fins[w.k], ind = tot("indirect_change");
  const weak = rows.filter(r => r.notches > 0).sort((a, b) => b.notches - a.notches);
  const debt = weak.length ? `${nm(weak[0].k)} has the biggest drop in interest cover: operating profit falls from ${weak[0].coverage_base.toFixed(1)} to ${weak[0].coverage_new.toFixed(1)} times its interest bill. ${weak[0].net_debt_base < 0 ? `It holds more cash than debt, so this is a warning about earnings and not about near-term solvency.` : `Its net debt is ${money(weak[0].net_debt_new)} after the shock.`}` : "No affected company sees its interest cover fall to a lower grade.";
  el.innerHTML = `<h3>${esc(shockText())}: who is exposed</h3>
  <h4>Conclusion</h4><p>${rows.length === 1 ? "One listed supplier loses" : rows.length + " listed suppliers lose"} about ${money(-tot("revenue_change"))} of revenue and ${money(-tot("ebit_change"))} of operating profit in the first year. The largest dollar loss is at ${esc(nm(big.k))} (${money(-big.revenue_change)}). The largest relative loss is at ${esc(nm(w.k))}, at ${pct(-w.revenue_change_pct)} of sales.</p>
  <h4>Why ${esc(nm(w.k))}</h4><p>${list(Object.entries(w.by_customer).map(([k]) => { const l = D.links.find(l => D.ids[l.s] === w.k && D.ids[l.c] === k); return `${esc(nm(k))} is ${pct(l.w, 0)} of its sales`; }))}. Only part of its costs fall with sales, so operating margin moves from ${pct(w.op_margin_base)} to ${pct(w.op_margin_new)}. ${w.net_debt_base < 0 ? `It has ${money(-w.net_debt_base)} more cash than debt to absorb the hit.` : `It carries ${money(w.net_debt_base)} of net debt.`}</p>
  <h4>Debt and second-round effects</h4><p>${esc(debt)} ${Math.abs(ind) > 1e6 ? `${money(-ind)} of the revenue loss reaches companies through other suppliers and not directly.` : "Nearly all the damage is direct, because few affected suppliers name each other as customers."}</p>
  <table><thead><tr><th>Company</th><th>Revenue</th><th>Of sales</th><th>Operating profit</th></tr></thead><tbody>${rows.slice(0, 6).map(r => `<tr><td>${esc(nm(r.k))}</td><td>${money(r.revenue_change)}</td><td>${pct(r.revenue_change_pct)}</td><td>${money(r.ebit_change)}</td></tr>`).join("")}</tbody></table>
  <h4>What would change this view</h4><p>Suppliers winning other business, price cuts on top of volume cuts, or customers that filings do not name. In past tests, this method missed a supplier’s yearly sales growth by ${(B.firms.after_split.mae_model * 100).toFixed(0)} points on average, so treat single-company figures as estimates.</p>`;
}


// Advanced analytics (web/advanced.js, parity-tested against Python).
let advTimer = null;
function advanced() {
  clearTimeout(advTimer);
  advTimer = setTimeout(() => {
    const { shocks, p } = st.res;
    const sens = A.sensitivity(net, D.fins, shocks, p, [.05, .10, .15, .20, .25, .30, .40]);
    const mx = Math.max(...sens.map(s => -s.revenue_change), 1);
    $("sens").innerHTML = sens.map(s => `<div class="bar red"><span>Cut ${pct(s.cut, 0)}</span><span class="track"><i style="width:${-s.revenue_change / mx * 100}%"></i></span><b>${money(s.revenue_change)}</b></div>`).join("");
    $("sens-cap").textContent = `Same shock, rescaled. At the current ${pct(-st.res.size, 0)} cut the model loses ${money(st.res.rows.reduce((a, r) => a + r.revenue_change, 0))} of supplier revenue in year one; the curve shows how nonlinear the inventory and second-round effects make that.`;
    const mc = A.monteCarlo(net, D.fins, shocks, p, { draws: 250, seed: 7 });
    const band = mc.total.revenue_change, eband = mc.total.ebit_change;
    const worst = st.res.rows[0];
    const wband = worst ? mc.companies[worst.k].revenue_change : null;
    $("mc").innerHTML = `<div class="rows">
      <div class="bar red"><span>Revenue, median</span><span class="track"><i style="width:62%"></i></span><b>${money(band.p50)}</b></div>
      <div class="bar"><span>Revenue, 90% band</span><span class="track"><i style="width:100%"></i></span><b>${money(band.p5)} to ${money(band.p95)}</b></div>
      <div class="bar red"><span>Profit, median</span><span class="track"><i style="width:62%"></i></span><b>${money(eband.p50)}</b></div>
      <div class="bar"><span>Profit, 90% band</span><span class="track"><i style="width:100%"></i></span><b>${money(eband.p5)} to ${money(eband.p95)}</b></div></div>
      <p class="note">250 draws, seed 7. ${worst ? `For ${esc(nm(worst.k))} alone the revenue band is ${money(wband.p5)} to ${money(wband.p95)} (median ${money(wband.p50)}). ` : ""}The band is about parameter doubt, not a forecast: it does not cover a customer sparing one supplier and ending another's contract.</p>`;
  }, 200);
}
// Contagion rounds (web/contagion.js, parity-tested against Python).
function propagation() {
  const { shocks, kind } = { shocks: st.res.shocks, kind: st.res.kind };
  if (kind !== "orders") {
    $("prop-rounds").innerHTML = '<p class="note">The round-by-round view decomposes orders cuts. Switch “What happens” to “Cuts its orders by” to see it.</p>';
    $("prop-tiers").innerHTML = "";
    $("prop-note").textContent = "";
    return;
  }
  const out = C.dollarImpact(net, D.fins, shocks, 1.0);
  const mx = Math.max(...out.perRound.map(v => -v), 1);
  $("prop-rounds").innerHTML = out.perRound.map((v, i) =>
    `<div class="bar ${i === 0 ? "red" : "blue"}"><span>Round ${i + 1}${i === 0 ? " (direct)" : ""}</span><span class="track"><i style="width:${-v / mx * 100}%"></i></span><b>${money(v)}</b></div>`).join("");
  $("prop-note").textContent = `Direct suppliers lose ${money(out.direct_revenue_change)}; rounds after the first add ${money(out.indirect_revenue_change)} (${(out.second_order_share * 100).toFixed(1)}% of the propagated total of ${money(out.total_revenue_change)}). The headline figure above comes from the fuller engine and will differ slightly: it adds inventory drawdowns and a same-quarter lag to the same shares.`;
  const prop = C.propagate(net, shocks, 1.0);
  const tiers = C.tierTable(net, prop);
  $("prop-tiers").innerHTML = tiers.map(t =>
    `<div class="bar"><span>Tier ${t.tier}</span><span class="track"><i style="width:${Math.min(100, t.firms.length * 10)}%"></i></span><b>${t.firms.length} ${t.firms.length === 1 ? "company" : "companies"}</b></div>`).join("")
    + `<p class="note" style="margin-top:12px">${tiers.map(t => `Tier ${t.tier}: ${t.firms.slice(0, 6).map(nm).join(", ")}${t.firms.length > 6 ? ` and ${t.firms.length - 6} more` : ""}`).join(". ")}</p>`;
}

function ranking() {
  const out = A.systemicRanking(net, D.fins, .20, { theta: D.params.typical, sameQuarter: D.params.sameQuarter, quarters: 8 });
  $("rank").tBodies[0].innerHTML = out.customers.slice(0, 10).map(r => `<tr data-k="${r.customer}"><td><button type="button">${esc(nm(r.customer))}</button></td><td class="neg">${money(r.revenue_change)}</td><td>${money(r.ebit_change)}</td><td>${r.suppliers_hit}</td><td>${r.damage_hhi.toFixed(2)}</td><td>${money(r.leontief_influence)}</td></tr>`).join("");
  label($("rank"));
}

function choke() {
  const m = {};
  D.links.forEach(l => { const f = D.fins[D.ids[l.s]], k = D.ids[l.c]; (m[k] ||= { k, v: 0, n: 0 }).v += l.w * f.revenue; m[k].n++; });
  const a = Object.values(m).sort((x, y) => y.v - x.v).slice(0, 14);
  $("choke").innerHTML = a.map(x => `<button type="button" class="bar blue" data-k="${x.k}"><span>${esc(nm(x.k))}</span><span class="track"><i style="width:${x.v / a[0].v * 100}%"></i></span><b>${money(x.v)}</b></button>`).join("") + '<p class="note" style="margin-top:16px">Distributors such as WT Micro, Arrow and TD Synnex rank high because they buy to resell. A cut there may only mean the end customer is buying through someone else.</p>';
}

const barSet = (id, items, unit) => { const mx = Math.max(...items.map(x => x[1])); $(id).innerHTML = items.map(([t, v, c]) => `<div class="bar ${c}"><span>${t}</span><span class="track"><i style="width:${v / mx * 100}%"></i></span><b>${v.toFixed(1)} ${unit}</b></div>`).join(""); };
function score() {
  const L = B.links, F = B.firms, P = B.profit.median_error;
  $("score-intro").textContent = `The question is conditional: if we knew how much a customer would cut, could we say how much each supplier would lose? Each test uses the customer shares from the previous year’s annual report.`;
  $("link-cap").textContent = `Each dot is one customer and one supplier in one year. On average a 10% change in purchases came with a ${(L.slope * 10).toFixed(0)}% change in that supplier’s sales to it (90% range ${(L.low * 10).toFixed(0)}% to ${(L.high * 10).toFixed(0)}%, ${L.n} cases). The scatter is wide, so any one case can be far off.`;
  const a = F.after_split;
  barSet("mae", [["Shockwave", a.mae_model * 100, "blue"], ["Follow the industry", a.mae_market * 100, ""], ["Assume no change", a.mae_zero * 100, ""]], "pts");
  $("mae").insertAdjacentHTML("beforeend", `<p class="note">${a.n} supplier-years from 2019 on. Nothing was fitted to these results. The gain over following the industry is small but consistent (${(a.gain_low * 100).toFixed(1)} to ${(a.gain_high * 100).toFixed(1)} points, 90% range). When a big customer cut hard, it called whether the supplier would beat or lag the industry ${(F.customer_cut.direction * 100).toFixed(0)}% of the time, in only ${F.customer_cut.n} cases.</p>`);
  barSet("pmae", [["Shockwave", P.model * 100, "blue"], ["Keep margin the same", P.same_margin * 100, ""], ["No costs fall", P.all_fixed * 100, ""]], "pts");
  $("pmae").insertAdjacentHTML("beforeend", `<p class="note">In points of sales, across ${B.profit.n} company-years with falling sales, given the actual sales drop.</p>`);
  const rows = B.tiers.filter(e => ["memory2023", "memory2019", "pc2023"].includes(e.id)).flatMap(e => e.rows.map(r => [e, r]));
  $("misses").tBodies[0].innerHTML = rows.map(([e, r]) => `<tr><td>${esc(e.title)}</td><td>${esc(nm(r.supplier))}</td><td>${pct(r.share, 0)}</td><td>${pct(r.model)}</td><td>${pct(r.actual)}</td></tr>`).join("");
  label($("misses"));
  const lr = B.severe.cases["LRCX 2022"];
  $("miss-note").textContent = `The lesson: in a real slump companies dump stock far faster than usual. In 2023 Lam’s sales fell ${pct(-lr.sales, 0)} but its purchases fell ${pct(-lr.purchases, 0)}. The “dumping stock fast” setting exists for this, and even that is too gentle.`;
}
function scatter() {
  const svg = $("scatter"), W = svg.clientWidth, H = svg.clientHeight, l = 46, b = 44, lim = .7, pts = B.links.points;
  const x = v => l + (v + lim) / (2 * lim) * (W - l - 10), y = v => 8 + (1 - (v + 1) / 2) * (H - b - 8), g = v => Math.expm1(v), tk = [-.5, -.25, 0, .5, 1];
  svg.innerHTML = tk.map(t => { const q = Math.log1p(t), X = x(q), Y = y(q); return `<line x1="${l}" x2="${W - 10}" y1="${Y}" y2="${Y}" stroke="var(--line-soft)" stroke-width="${t ? 1 : 2}"/><text x="${l - 6}" y="${Y + 4}" text-anchor="end">${pct(t, 0)}</text>` + (Math.abs(q) <= lim ? `<line y1="8" y2="${H - b}" x1="${X}" x2="${X}" stroke="var(--line-soft)" stroke-width="${t ? 1 : 2}"/><text x="${X}" y="${H - b + 18}" text-anchor="middle">${pct(t, 0)}</text>` : ""); }).join("")
    + `<text x="${(W + l) / 2}" y="${H - 6}" text-anchor="middle">Change in customer’s purchases</text>`
    + pts.map((p, i) => `<circle data-i="${i}" cx="${x(p.x)}" cy="${y(p.y)}" r="4.5" fill="var(--accent)" fill-opacity=".45" stroke="#ffffff"/>`).join("")
    + `<line x1="${x(-lim)}" y1="${y(-lim * B.links.slope)}" x2="${x(lim)}" y2="${y(lim * B.links.slope)}" stroke="var(--red)" stroke-width="2"/>`;
  svg.onpointermove = e => { const p = pts[e.target.dataset?.i], t = $("tip"); t.hidden = !p; if (p) { t.textContent = `${nm(p.supplier)} selling to ${nm(p.customer)}, year to ${p.period}: customer’s purchases ${pct(g(p.x), 0)}, supplier’s sales to it ${pct(g(p.y), 0)}`; t.style.left = Math.min(innerWidth - 270, e.clientX + 14) + "px"; t.style.top = e.clientY + 14 + "px"; } };
  svg.onpointerleave = () => $("tip").hidden = true;
}

function fixed() {
  const s = D.stats, P = D.params;
  $("nf").textContent = s.filings.toLocaleString("en-US"); $("asof").textContent = D.asof;
  $("mask-intro").textContent = `Many reports now say “Customer A”. They also print that customer’s share for the year before, and an older report may have named the customer with exactly that share. Matching those fingerprints named ${s.unmasked} hidden customers. Tested on ${s.unmask_checked} cases where the filing gives the name elsewhere, it was right ${s.unmask_right} times. These are the ones in today’s network.`;
  $("masks").tBodies[0].innerHTML = D.unmasked_now.sort((a, b) => b.share - a.share).map(u => `<tr><td>${esc(nm(u.supplier))}</td><td>${esc(nm(u.customer))}${u.method === "likely" ? " (probable)" : ""}</td><td>${pct(u.share)}</td><td>${esc(u.quote)} <a href="${esc(u.url)}" target="_blank" rel="noopener">Filing</a></td></tr>`).join("");
  label($("masks"));
  $("method-list").innerHTML = [`Software read ${s.filings.toLocaleString("en-US")} annual reports from ${s.companies} companies and pulled out ${s.links.toLocaleString("en-US")} statements that a customer was a given share of sales. Each keeps its source sentence.`,
    `A customer’s cut reduces a supplier’s sales by the size of the cut times that customer’s share. The supplier then orders less from its own suppliers, and so on until the effect dies out.`,
    `Costs follow each company’s own history, blended with the group average when its history is thin. On average a 10% drop in sales cuts cost of sales by ${(P.group_betas.cogs_beta * 10).toFixed(1)}% and overheads by ${(P.group_betas.opex_beta * 10).toFixed(1)}%.`,
    `Companies usually close only ${(P.typical * 100).toFixed(0)}% of an unwanted stock pile each quarter. We expected far more. The data said otherwise, so the default follows the data.`,
    `Tax is 21% of the change in profit. Working capital uses each company’s own receivables, stock and payables.`].map(x => `<li>${x}</li>`).join("");
  $("limits").innerHTML = [`It does not predict whether a customer will cut. It answers what follows if one does.`,
    `Companies must name a customer only in some cases, usually above 10% of sales. Smaller links are missing, so damage is understated.`,
    `Samsung, TSMC and other foreign companies appear only as customers. They do not file US annual reports, so shocks cannot pass through them.`,
    `Every order is treated as falling equally. A real cut may spare one supplier and end another’s contract.`,
    `Prices, lawsuits, share buybacks and management’s response are left out.`,
    `Skyworks completed its merger with Qorvo in October 2026. The figures here are from Skyworks’ report before the deal, and Qorvo is left out.`].map(x => `<li>${x}</li>`).join("");
}

function draw() {
  solve(); headline(); map(); table(); detail(); memo(); advanced(); propagation();
  $("who").value = st.cos.length === 1 ? st.cos[0] : "group";
  $("who").options[$("who").options.length - 1].textContent = list(st.cos.map(nm)); if (st.cos.length > 1) $("who").value = "group";
  document.querySelectorAll("#presets button").forEach((b, i) => b.setAttribute("aria-pressed", PRESETS[i].c.join() === st.cos.join() && PRESETS[i].size === +$("size").value && $("kind").value === "orders"));
}
const pick = k => { st.sel = k; map(); table(); detail(); };
$("presets").innerHTML = PRESETS.map(p => `<button type="button">${p.t}</button>`).join("");
$("presets").onclick = e => { const i = [...$("presets").children].indexOf(e.target); if (i < 0) return; st.cos = PRESETS[i].c.filter(k => buyers.includes(k)); $("size").value = PRESETS[i].size; $("kind").value = "orders"; st.sel = null; draw(); };
$("who").onchange = () => { st.cos = [$("who").value]; st.sel = null; draw(); };
for (const id of ["kind", "len", "mood"]) $(id).onchange = draw;
$("size").oninput = draw;
$("map").onclick = e => { const k = e.target.closest("[data-k]")?.dataset.k; if (k) pick(k); };
$("map").onkeydown = e => { const k = e.target.dataset?.k; if (k && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); pick(k); document.querySelector(`#map [data-k="${k}"]`)?.focus(); } };
$("losers").tBodies[0].onclick = e => { const k = e.target.closest("tr")?.dataset.k; if (k) { pick(k); $("detail").scrollIntoView({ block: "nearest" }); } };
$("rank").tBodies[0].onclick = e => { const k = e.target.closest("tr")?.dataset.k; if (k) { st.cos = [k]; st.sel = null; draw(); $("ask").scrollIntoView(); } };
$("choke").onclick = e => { const k = e.target.closest("button")?.dataset.k; if (k) { st.cos = [k]; st.sel = null; draw(); $("ask").scrollIntoView(); } };
$("q").oninput = () => { st.q = +$("q").value; map(); };
let timer = null;
$("play").onclick = () => {
  if (timer) { clearInterval(timer); timer = null; $("play").textContent = "Play"; return; }
  st.q = 0; $("q").value = 0; map(); $("play").textContent = "Pause";
  timer = setInterval(() => { st.q++; $("q").value = st.q; map(); if (st.q >= 8) { clearInterval(timer); timer = null; $("play").textContent = "Play"; } }, 750);
};
$("copy").onclick = async () => { try { await navigator.clipboard.writeText($("memo").innerText); $("copied").textContent = "Copied"; } catch { $("copied").textContent = "Select the memo and copy it by hand"; } setTimeout(() => $("copied").textContent = "", 2500); };
// No restored state: the page always opens on the published base case
// (Apple cuts orders 20% for a year) so the headline is reproducible.
st.q = 4; $("q").value = 4;
fixed(); choke(); ranking(); score(); draw(); scatter();
const ro = new ResizeObserver(() => { map(); scatter(); }); ro.observe($("map")); ro.observe($("scatter"));
// Bridge for account.js: read/apply the current scenario without touching the engine.
window.ShockwaveUI = {
  companyName: nm,
  buyers: () => [...buyers],
  getScenario: () => ({
    cos: [...st.cos], size: +$("size").value, kind: $("kind").value,
    len: $("len").value, mood: $("mood").value,
    headline: $("headline").textContent, sel: st.sel,
    label: shockText(),
  }),
  applyScenario: sc => {
    st.cos = sc.cos.filter(k => buyers.includes(k));
    if (!st.cos.length) st.cos = ["AAPL"];
    $("size").value = sc.size; $("kind").value = sc.kind;
    $("len").value = sc.len; $("mood").value = sc.mood; st.sel = null;
    draw();
    document.getElementById("model").scrollIntoView();
  },
  shockCustomer: k => { st.cos = [k]; st.sel = null; draw(); document.getElementById("model").scrollIntoView(); },
};
}
