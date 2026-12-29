# Celesys page and workspace coverage

## Scope

29 December 2026 · Chromium 131 · 146 of 146 browser targets passed across the two viewport sizes. Focused follow-up runs also passed all ten related-directory checks (one tool per task group at each size) and twelve route renders covering the updated market shortcuts, trading desk, options, home, research alias and India page.

The six sections own 22 canonical routes. The 50 menu entries are tools inside the research workspace. They include launchers for Active Trading and Today’s Setups. Counting all 50 as independent web pages would inflate the inventory.

Each row below traces one browser target to its owner or original renderer group. Chromium opened each target in an isolated context at 390 × 844 and 1440 × 1000. The checks fail on empty content, missing titles, uncaught JavaScript errors, missing local scripts or styles, or document overflow beyond two pixels. Menu probes additionally check the tool heading and original visible panel, or the corresponding overlay or embedded frame. Some tools share the Decision panel. Visibility does not establish that every sub-control or calculation is correct.

The runner intercepts requests and uses local HTML and extracted page renderers. External resources are blocked. Market APIs deliberately return unavailable responses. Local menu checks use a synthetic full-access identity and a synthetic ticker. The standalone and embedded Today’s Setups checks use the access gate. The initial report needs to settle before selecting a tool. Invoking both within the same JavaScript task produced intermittent panel timeouts during harness development.

## Reproduce

From the repository root with Python 3.11+, FastAPI, Node, Python Playwright and Chromium available, run the following. Set `CHROMIUM_PATH` for a custom browser binary. Output is one JSON object per target and width. A failed check or an unknown requested ID returns a nonzero status.

```sh
python qa/page_matrix.py > page-results.jsonl
python qa/compare_stocks.py
python qa/page_matrix.py /india /decide/options analysis toptrades
```

This complements the access and chart tests in `qa/browser.spec.cjs`. Live quotes, provider timestamps, authenticated customer journeys, chart rendering from external dependencies, broker execution and investment performance remain outside this test.

## Routes

| Section | URL | 390 px | 1440 px |
|---|---|---|---|
| Research | `/` | Pass | Pass |
| Research | `/agents` | Pass | Pass |
| Markets | `/markets` | Pass | Pass |
| Markets | `/india` | Pass | Pass |
| Decide | `/decide/options` | Pass | Pass |
| Decide | `/trading/` | Pass | Pass |
| Decide | `/options/india` | Pass | Pass |
| Decide | `/options/us` | Pass | Pass |
| Decide | `/trading-next/` | Pass | Pass |
| Decide | `/today` | Pass | Pass |
| Learn | `/learn` | Pass | Pass |
| Learn | `/learn/how-to-read-option-chain` | Pass | Pass |
| Learn | `/learn/open-interest-and-pcr` | Pass | Pass |
| Learn | `/learn/paper-trading-checklist` | Pass | Pass |
| Learn | `/methodology` | Pass | Pass |
| Products | `/marginradar/` | Pass | Pass |
| Company | `/about` | Pass | Pass |
| Company | `/contact` | Pass | Pass |
| Company | `/faq` | Pass | Pass |
| Company | `/privacy` | Pass | Pass |
| Company | `/terms` | Pass | Pass |
| Company | `/disclaimer` | Pass | Pass |
| Alias | `/research` | Pass | Pass |

The research alias serves the home template. The server redirects `/options` to `/options/india` and the retired NextStep planner to MarginRadar. The retired Saathi page returns 410. These redirect and retirement definitions were read from source. The design-system preview, static fragments, provider endpoints and search-engine verification file are outside the user-facing inventory.

## Menu tools

| Renderer | Tool | Test ID | 390 px | 1440 px |
|---|---|---|---|---|
| overview | Summary | `quick` | Pass | Pass |
| research | AI Analysis | `analysis` | Pass | Pass |
| research | DCF Valuation | `dcf` | Pass | Pass |
| research | Research | `equity` | Pass | Pass |
| tools | Compare Stocks | `compare` | Pass | Pass |
| decide | Analyze Stock | `decision` | Pass | Pass |
| decide | Tomorrow's Open | `tomorrowbrief` | Pass | Pass |
| decide | Dashboard | `fundadashboard` | Pass | Pass |
| decide | Engines | `engines` | Pass | Pass |
| decide | Top Trades | `toptrades` | Pass | Pass |
| decide | Top Investments | `topinvest` | Pass | Pass |
| decide | Smart Money v3 | `smv3` | Pass | Pass |
| decide | Smart Money | `smartmoney` | Pass | Pass |
| decide | Micro-Cap Hunter | `mchunter` | Pass | Pass |
| decide | Intraday Setups | `intraday` | Pass | Pass |
| decide | Positioning | `positioning` | Pass | Pass |
| decide | Diamond Hunter | `diamond` | Pass | Pass |
| decide | Analyst Coverage | `analyst` | Pass | Pass |
| decide | Pro Scan | `proscan` | Pass | Pass |
| decide | ETF Scanner | `etfscanner` | Pass | Pass |
| decide | Reports | `reports` | Pass | Pass |
| decide | PMS | `pms` | Pass | Pass |
| dream | Dream Portfolio | `dreamportfolio` | Pass | Pass |
| dream | Multibagger Hunter | `multibagger` | Pass | Pass |
| dream | Momentum Radar | `momentumradar` | Pass | Pass |
| dream | High-Prob Setups | `highprob` | Pass | Pass |
| dream | Options Pulse | `optionspulse` | Pass | Pass |
| dream | Trade Ticket | `tradeticket` | Pass | Pass |
| dream | Micro-Cap Challenge | `microcap` | Pass | Pass |
| trading | Algo Trades | `trades` | Pass | Pass |
| trading | Smart Trades | `smarttrades` | Pass | Pass |
| trading | Stock Intel | `stockintel` | Pass | Pass |
| trading | Scanner | `scanner` | Pass | Pass |
| trading | Valuation | `valreport` | Pass | Pass |
| trading | Backtest | `backtest` | Pass | Pass |
| trading | Journal | `journal` | Pass | Pass |
| trading | AI Assistant | `aiassist` | Pass | Pass |
| markets | Top Performers | `indices` | Pass | Pass |
| markets | Market Daily | `daily` | Pass | Pass |
| markets | News Impact | `newsimpact` | Pass | Pass |
| markets | Global Assets | `assets` | Pass | Pass |
| movers | Top Movers | `movers` | Pass | Pass |
| moat | Moat Analysis | `moat` | Pass | Pass |
| structural | Structural Change | `structural` | Pass | Pass |
| intradayopt | Intraday Options | `intradayopt` | Pass | Pass |
| scanner360 | 360° Scanner | `scanner360` | Pass | Pass |
| tools | Finance Tools | `finance` | Pass | Pass |
| tools | Education | `education` | Pass | Pass |
| decide | Active Trading | `_active` | Pass | Pass |
| dream | Today’s Setups | `_today` | Pass | Pass |
