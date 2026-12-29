# Shockwave

**If Apple cuts its orders by 20% for a year, which chip suppliers get hurt, and by how many dollars?**

Shockwave reads annual reports filed with the SEC, works out who sells to whom, and carries a customer's cut through to each supplier's revenue, margin, cash and debt.

For Apple at 20%: five listed suppliers lose about $3.0B of revenue and $1.2B of operating profit in the first year. Qualcomm loses the most dollars ($1.8B). Cirrus Logic loses the largest share of its sales (17.8%).

## What is here

| Piece | Where |
|---|---|
| Interactive map, damage table, memo and scorecard | open `web/index.html` |
| Excel model with live formulas, a three-statement forecast and DCF for Cirrus Logic | `Shockwave_model.xlsx` |
| The engine | `shockwave/engine.py`, about 200 lines |
| Sensitivity, Monte Carlo bands, systemic ranking, CLI | `shockwave/advanced.py`, `shockwave/cli.py`, and the advanced section of the web page |
| Contagion rounds, vulnerability ranking, joint shocks with correlated Monte Carlo and tail risk, historical casebook | `shockwave/contagion.py`, `shockwave/vulnerability.py`, `shockwave/scenarios.py`, `shockwave/casebook.py` |
| Network centrality (PageRank, eigenvector, betweenness) reported alongside the vulnerability ranking | `shockwave/centrality.py` |
| Named scenarios saved to JSON, reloaded and diffed firm by firm | `shockwave/persistence.py` |
| Every customer link, with its source sentence and filing | `data/links.json` |
| Every test score | `data/backtest.json` |

## How it works

1. **Read.** `extract.py` pulls statements such as "Apple was 91% of sales" out of 1,152 annual reports from 77 companies (2010 to 2026). It uses rules, not an AI model. It found 1,180 links to named customers.
2. **Unmask.** Many reports now say only "Customer A", but print that customer's share for earlier years. If an older report named a customer with exactly those shares, it is the same customer. This named 35 hidden customers. On 44 cases where the answer was known, it was right 42 times.
3. **Spread.** A supplier's sales fall by the cut times the customer's share. The supplier then orders less from its own suppliers.
4. **Cost.** Costs fall by less than sales. How much less comes from each company's own history, blended with the group's when that history is thin.

## Advanced: uncertainty, sensitivity and systemic risk

The base case above is one scenario with calibrated settings. Three additive tools stress-test it; none of them changes the base numbers, the accuracy figures or the limits below.

- **Sensitivity.** Sweeping Apple's cut from 5% to 40% moves first-year supplier revenue loss from about $0.76B to $6.1B (10%: $1.5B, 20%: $3.0B, 30%: $4.5B), so the damage is close to proportional, with inventory and second-round effects adding a little curvature.
- **Monte Carlo.** With the cut size, the pass-through of a cut to suppliers, stock-adjustment speed and each company's cost responses all jittered per draw (1,000 draws, seed 7), the Apple 20% scenario gives a median revenue loss of $3.0B with a 90% band of $1.9B to $4.1B, and a median operating-profit loss of $1.2B (90% band $0.72B to $1.7B). The pass-through spread comes from the backtest slope range. The band covers parameter doubt, not a customer sparing one supplier and ending another's contract. Python and the browser use the same seeded random draws, and a parity test keeps them equal.
- **Systemic ranking.** Shocking every named customer by a standardised 20% order cut ranks Apple second by supplier revenue lost ($3.0B, 5 suppliers), behind distributor WT Micro ($10.8B) — with the caveat that distributors buy to resell, so a cut there may only mean the end customer switched channel. The ranking also reports Leontief (all-paths) influence and damage concentration. From the supplier side, Cirrus Logic is the most concentrated company in the network: Apple is 91% of its sales (customer HHI 0.83).
- **Joint shocks and a CLI.** Several customers can be shocked at once, in the web presets and on the command line:

```
python -m shockwave.cli --customer AAPL --cut 20 --sensitivity 5,10,20,30,40 --monte-carlo 1000
python -m shockwave.cli --customer AAPL,MSFT --cut 30 --kind demand
python -m shockwave.cli --ranking
python -m shockwave.cli --customer AAPL --cut 20 --json
```

## Advanced: contagion, vulnerability, joint tails, and a casebook

Four more additive modules, each with its own tests, each kept separate from the base engine so the headline numbers above do not move.

- **Contagion rounds** (`contagion.py`, and the Contagion section of the web page). The engine's headline mixes direct and second-round damage; this decomposes it. Round 1 is the shocked customer's own suppliers, round *k* is what round *k−1*'s victims pass on to their suppliers, with an optional damping factor for firms absorbing part of a loss before cutting orders. The iteration is the Neumann series of the Leontief system `(I − aWM)⁻¹Wu`, and the tests check the rounds against hand-computed chains and against the closed-form solve on random graphs. For Apple at 20%: round 1 is about $3.07B and everything after it adds about $31M (1.0%) — on the *named* links, second-order damage is real but small, because few of Apple's suppliers name each other as customers. That is a statement about the filings, not about the real supply web, which reaches further than the SEC naming threshold.
- **Vulnerability ranking** (`vulnerability.py`, and the Vulnerability tab in the workbook). A composite score in [0, 1] for every firm with financials: customer concentration (HHI, weight 0.35), named-customer exposure (0.25), operating leverage (0.20) and liquidity (0.20), each component documented in the module and bounded by construction. Cirrus Logic ranks first (HHI 0.83 from Apple alone). The score ranks fragility before anyone cuts; it is not a probability of distress.
- **Joint shocks, correlated Monte Carlo, tail risk** (`scenarios.py`). Joint runs report the interaction term — what two customers cutting together add beyond the sum of their separate shocks. The Monte Carlo ties the customers' cut sizes together with a Gaussian copula (one correlation, or a full matrix), because real capex cuts arrive together; and the output is summarised in the tail, not just the middle: value-at-risk and expected shortfall of the revenue loss at 95% and 99%. Seeded, like everything else here.
- **A casebook, not just an average** (`casebook.py`, `python -m shockwave.cli --casebook`). Named historical episodes with the model's number next to what happened, read straight from the backtest output and never tuned. Ultra Clean 2023 is the headline miss (model −10%, actual −27%); Ichr 2019 missed the same way (model −11%, actual −25%); Ultra Clean 2019 missed in the opposite direction (model −10%, actual −3%). A fourth case, Intel in the 2023 PC slump (model −4%, actual −24%), is now the largest miss in the book. Across the four cases the average miss is 14.3 points, three understated and one overstated. A model that only ever missed one way would be biased; this one is imprecise in both directions, and the casebook shows both.
- **Network centrality** (`centrality.py`, `python -m shockwave.cli --centrality`). The vulnerability score reads each firm's own filings row; centrality reads the whole graph. PageRank follows the money from customers to their suppliers' suppliers (Intel and Fabrinet top it — deep suppliers to well-connected buyers); eigenvector centrality reads the dense core (Apple 1.00, Cirrus Logic 0.77); Brandes betweenness counts shock paths through a firm — on this sparse named-link graph almost every firm scores zero, which is itself the finding: the filings web is mostly one hop deep. Centrality is reported *alongside* the vulnerability ranking as an extra signal and never blended into the composite; a test pins the ranking to be exactly what the composite produces alone.
- **Scenario report export** (`report.py`). Any saved scenario renders to one self-contained Markdown report: the inputs (shocks, engine parameters, snapshot date), the headline impact, the top firm impacts with rating migration, an optional comparison against the base case (totals side by side plus the largest per-firm differences, computed with the scenario differ), and method notes that state what the figures are and are not. The report is a pure function of its inputs -- same scenario, same document, byte for byte -- and the tests hold its figures to the locked base case and to a save/load round trip.
- **An FX channel** (`fx.py`). The base model moves volumes; this layers translation on top: given currency moves against the dollar and per-firm shares of revenue denominated in each currency, each firm's scenario-level revenue and profit are revalued by its weighted move. The filings carry no currency split, so exposures are analyst-supplied scenario assumptions and the output labels them as such -- with no moves supplied the channel is off and every number is the base engine's, bit for bit (a test holds the locked base case under it). Translation only: no volumes, orders or inventories change, and profit is revalued at the revenue weight, an approximation the module states rather than hides.
- **Bootstrap confidence intervals** (`bootstrap.py`). Per-supplier intervals, not just bands on the total: the uncertain parameters (cut size, pass-through, inventory speed, cost elasticities) are resampled over the same documented distributions and seeded PRNG as the Monte Carlo, and each top supplier gets a percentile interval at a stated level next to its point estimate. The point estimate is the plain deterministic run -- for the base case, the locked $3.026B / Qualcomm $1.767B to the dollar -- never the median of the draws. With every spread set to zero the intervals collapse exactly onto the point estimates, and the tests hold that.
- **Reverse stress testing** (`reverse.py`). The forward tools ask what a given cut does; this asks the committee's question -- what cut on one customer produces a given total revenue loss? Bisection over full engine runs (no linear shortcut, so the inventory curvature is in the answer), with the bracket's monotonicity checked on every step. A target beyond even a 100% cut comes back labelled unreachable, with the worst case the model can produce stated instead of a fabricated solution. For Apple, the solver recovers the base case's 20% from its $3.026B loss, and prices a $5B loss at a cut of roughly 33%.
- **Named scenarios** (`persistence.py`). Any scenario — shocks, engine parameters, horizon — can be saved to a small versioned JSON file, reloaded later and rerun exactly (the round trip is tested bit-for-bit), and two saved scenarios can be diffed firm by firm: what does Apple at 30% add over Apple at 20%? Per firm: Qualcomm −$883M more revenue, Skyworks −$236M, Amkor −$211M, Cirrus Logic −$177M; −$1.5B in total.

```
python -m shockwave.cli --customer AAPL --propagation
python -m shockwave.cli --vulnerability
python -m shockwave.cli --centrality
python -m shockwave.cli --customer AAPL,MSFT --joint-tail 500 --rho 0.5
python -m shockwave.cli --casebook
python -m shockwave.cli --customer AAPL --cut 20 --save-scenario apple20.json
python -m shockwave.cli --diff apple20.json apple30.json
```


## Does it work?

The tests are conditional: given what the customer did, how close is the supplier's result? Each uses customer shares from the prior year's annual report.

| Test | Shockwave | Follow the industry | Assume no change |
|---|---|---|---|
| Average miss on yearly sales growth, 118 supplier-years since 2019 | 11.8 pts | 13.0 pts | 15.1 pts |

| Test | Shockwave | Keep the margin the same | No costs fall |
|---|---|---|---|
| Typical miss on operating profit, 195 years of falling sales | 3.3 pts of sales | 5.2 | 6.0 |

The sales gain over the industry is small but consistent: 0.5 to 1.9 points (90% range). The sales test has no fitted settings. The profit test is given the actual sales drop and uses cost responses estimated only from earlier years.

**Where it fails.** When it is told only that a middle company lost sales, it badly underestimates a real slump. In 2023 Ultra Clean's sales fell 27% and the model said 10%. Companies in a slump cut purchases much faster than in normal times.

**Link accuracy.** In the last hand check, all 50 randomly drawn links agreed with the words quoted from the filing. Earlier rounds found mistakes, which are fixed and kept as tests in `tests/test_extract.py`.

## Limits

- It does not predict whether a customer will cut.
- Companies usually name only customers above 10% of sales, so damage is understated.
- Foreign companies such as Samsung and TSMC appear as customers only.
- When a report names two big customers but gives one combined figure, each gets the average. Qualcomm's Apple share is one of these.
- The interest cover grade uses Damodaran's published bands. It is not an agency rating and it ignores cash.

## Run it

```
pip install -r requirements.txt
python -m pytest                                          # Python, JavaScript (needs Node) and Excel must agree
export SHOCKWAVE_CONTACT="your name and contact address"  # the SEC asks downloaders to identify themselves
python -m shockwave.build                                 # download and read every filing
python -m shockwave.backtest
python -m shockwave.export 2026-12-26                     # refresh the website's data
python -m shockwave.excel 2026-12-26 Shockwave_model.xlsx # rebuild the workbook, then open and save it once
```

The website and the tests work without any download. A research project, not investment advice.
