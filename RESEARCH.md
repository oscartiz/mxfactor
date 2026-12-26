# MXFactor 1.0 · Mexican equity statistical arbitrage

[Quick start](README.md#run-the-study) · [Results](reference/summary.csv) · [Scenario comparison](reference/scenarios.csv)

## Investment decision

**Keep the strategy out of live trading.** From January 2, 2024 through December 24, 2026, the baseline simulation made MXN 38,072.55 before expenses and lost **MXN 122,283.33 after expenses** on MXN 1 million. The hedge contained measured exposure to the Mexican stock market. The return earned on each peso traded was too small for the volume of orders.

The risk stop triggered on January 24, 2025. The portfolio liquidated on the following available open and stayed in cash. The chart’s flat stretch represents suspended trading. Removing just that stop increased the simulated loss to MXN 372,145.87, including estimated charges to close the remaining portfolio. The latest paper state is **HALT**, with no inventory and no pending tickets.

### What the three periods tell us

Each period starts independently with MXN 1 million and no positions. Figures are cumulative, in pesos. Orders count executed tickets, including separate tickets to cross through zero. They are correlated decisions within baskets, so 2,109 fills do not imply 2,109 independent observations.

| Period | Rebalance decisions¹ | Orders | Gross P&L | Net P&L | Return | First halt |
|---|---:|---:|---:|---:|---:|---|
| Development 2019–21 | 46 | 1,576 | 22,165.06 | −99,491.24 | −9.95% | Nov 26, 2019 · missing marks |
| Validation 2022–23 | 42 | 1,474 | −10,473.74 | −122,855.11 | −12.29% | Oct 28, 2022 · drawdown |
| Evaluation 2024–26 | 54 | 2,109 | 38,072.55 | **−122,283.33** | **−12.23%** | Jan 24, 2025 · drawdown |

¹ Counts refer to scheduled rebalance decisions. An individual order may fail to fill. The 2019 halt followed missing Liverpool C‑1 quotes. Four unfilled instructions remained in the audit log. Validation and evaluation had no unfilled baseline orders. The portfolio spent only 267 of 749 evaluation closes invested. Results include 2024 losses of MXN 114,251.57, another MXN 8,031.76 lost in 2025, and zero P&L in 2026. [Annual attribution](reference/annual.csv)

The universe and rule set were chosen for this study. This is a retrospective chronological evaluation with earlier research on overlapping Mexican stock histories. It is susceptible to survivorship, data revisions and model selection. There is no independent live track record.

### Where the edge disappeared

| Evaluation cash flow | MXN |
|---|---:|
| Stock price movement | +39,713.02 |
| Distributions after short obligations | −1,640.47 |
| Gross profit | **+38,072.55** |
| Commissions | −126,562.42 |
| Spread and slippage | −18,772.71 |
| Stock borrow | −15,020.74 |
| Net profit | **−122,283.33** |

Total expenses were MXN 160,355.88 using unrounded inputs. Turnover was MXN 23,465,891.19, including purchases and sales. Gross profit divided by turnover gave a break-even **16.22 basis points of all-in cost per peso traded**. Expenses consumed **68.34 basis points**. Of the 2,109 orders, 2,105 incurred the MXN 60 minimum. Even with that minimum waived, holding those exact orders fixed produces a loss of MXN 19,186.77.

The portfolio held 26.7 stocks on an average invested close and traded 29 distinct names. Its average gross exposure while invested was 35.42% of equity. The realized slope of net portfolio returns against the IPC on trading or invested days was −0.0024. Peak net peso exposure was 0.93%, and maximum absolute sector imbalance was 0.55%. These measurements indicate little realized market exposure. They cannot rule out exposure to currency, rates, commodity prices, jumps or changing betas.

Mean cross-sectional rank correlation between raw reversal scores and subsequent stock returns was +0.0585 over 54 observations. This small positive association measures ranking quality before trading costs. The maximum drawdown on estimated liquidation equity was 12.28%. The stop uses marked equity before the exit reserve. Opening gaps and execution costs can take the realized loss beyond 12%.

### Distinguish repricing from rerunning the strategy

The [fixed-order analysis](reference/repricing.csv) and dashboard sliders keep shares, dates, borrow days and stop timing unchanged. The [portfolio replays](reference/scenarios.csv) independently recalculate orders, capital, fees, borrowing and halts. A less expensive account can trade longer, so the two comparisons answer different questions.

| Evaluation replay | Net MXN | Return |
|---|---:|---:|
| Baseline | −122,283.33 | −12.23% |
| Waive commission minimum | −100,999.04 | −10.10% |
| Remove drawdown stop | −372,145.87 | −37.21% |
| Rebalance every 20 sessions | −113,445.06 | −11.34% |
| Trade only when modeled reversion covers costs | −30,711.18 | −3.07% |
| Start with MXN 10 million | −646,306.22 | −6.46% |
| Restrict shorts to exact ticker matches on indicative list | −123,578.93 | −12.36% |
| Hypothetical 3 bp commission, no minimum, 3 bp execution, 3% borrow | +3,312.60 | +0.33% |
| Same terms with 4 bp execution | −3,634.79 | −0.36% |
| Zero commissions, execution costs and borrow | +62,902.47 | +6.29% |

**The low-cost result is fragile.** One extra basis point of execution cost erased the gain. Even the cheaper scenario lost 3.18% in validation. No broker was identified offering those exact combined terms. The cost filter rejected 141 scheduled evaluation baskets and accepted eight. Its remaining loss and the capital experiment argue against scaling up. The report includes 18 runs per window, counting the baseline. The variations are diagnostic and cannot serve as independent confirmations.

A 4,000-path circular moving-block bootstrap of daily peso changes produced a middle 95% range of **−182,750 to −65,340 MXN**. It uses 21-session blocks, seed 1743 and a truncated last block. It includes post-halt idle days and any final exit reserve. Resampling a stopped path does not regenerate model fits, trading decisions or new stops. The range describes that historical sample. It is not a forecast or a selection-adjusted test of profitability.

## Reproduce the study

The repository includes aggregate results and request metadata. Local data downloads, raw execution histories and user-specific runs stay outside Git. Use the commands below from the checkout with Python 3.10+ and the IANA Mexico City time zone. The December 25 request cutoff produces a last trading session of December 24 in the original sample. Later provider revisions can affect the results.

    python3 -m mxfactor refresh --through 2026-12-25
    python3 -m mxfactor run
    python3 -m mxfactor verify
    python3 -m mxfactor scan --as-of 2024-01-02

Open reports/mxfactor/index.html locally. Select a period and use the day slider to inspect equity and gross exposure. The drawdown comparison shows the alternative path. The four cost sliders reprice the historical orders. The checks at the bottom always apply to the latest period.

Use a separate output directory for each alternative.

```sh
python3 -m mxfactor run --out runs/filtered --gate
python3 -m mxfactor run --out runs/slow --frequency 20
python3 -m mxfactor run --out runs/large --capital 10000000
python3 -m mxfactor run --out runs/restricted --deny-short AMXB --deny-short BBAJIOO
python3 -m mxfactor run --out runs/cheap --commission-bp 3 --minimum 0 --impact-bp 3 --borrow-pct 3
python3 -m mxfactor run --out runs/stress --commission-bp 10 --minimum 60 --impact-bp 20 --borrow-pct 20 --vat-pct 16 --long-tax-pct 10
```

One bp equals 0.01%. Percent inputs take whole percentage points. `--gross` and `--max-dd` take fractions. `--horizon` sets the residual window and `--inertia` sets the turnover penalty. `--as-of` uses the last session through that date. The loader validates the whole archive and cannot recreate older vintages of revised prices.

### Daily research procedure

```sh
python3 -m mxfactor refresh --data snapshots/new.zip
python3 -m mxfactor run --data snapshots/new.zip --out runs/new
python3 -m mxfactor verify --data snapshots/new.zip --out runs/new
python3 -m mxfactor scan --data snapshots/new.zip
```

1. Give each refresh an unused path. This is the only command requiring a network connection. It retrieves data through yesterday in Mexico City, validates all histories and saves a new archive. Keep prior versions. Review provider revisions, splits, abnormal moves and missing or stale marks before interpreting a run.
2. Check the manifest and local quality log in `reports/mxfactor/quality.csv`. An ingestion failure should be investigated against issuer data. A successful process can still produce **NO_GO**. Read [readiness.json](reference/readiness.json) and the paper state.
3. The scanner replays its selected period from inception. It does not know any brokerage inventory. `HALT` persists through that period even with newer prices. The risk controller still attempts open exits. `HISTORICAL_ONLY`, `STALE` and `expired` identify older decisions. Archived proposals are retained for audit. `LOCATE_REQUIRED` indicates modeled short sales. `REVIEW` and `FLAT` describe the simulated book. All records have `live_orders=false`.
4. A fresh scan checks Mexico City time and expires at 07:00 on the next assumed business day. Its conservative weekday calendar skips January 1, May 1 and December 25. It can expire early on other exchange holidays. The saved paper snapshot is evaluated at midnight on the collection date. Replaying January 2, 2024 reproduces the signed orders modeled at the January 3 open.
5. Preserve the snapshot, settings and reports together. These are review artifacts. The package cannot place orders or resolve broker fills, margin, recalls or partial execution. Avoid resetting a failed period to bypass its halt.

### Testing and release

    python3 -m unittest discover -s tests
    python3 tools/build.py
    python3 tools/figure.py

The tests cover constrained allocation, simulated orders, borrow accrual, stale marks, missed executions, exit reserves, timing and data integrity. The historical checks require the original sample period and a default baseline report in the local paths above. They also reconstruct NAV independently using raw data and signed changes in inventory. Run the figure script after the full reference study to regenerate the aggregate return chart.

The application builder packages only code and the report template. Run commands with python3 dist/mxfactor.pyz instead of python3 -m mxfactor to use it. The writer stages outputs, checks previous files and updates the report manifest last. Digests detect changes but cannot authenticate the data source.

## Research specification

### Public data and economic coverage

The [source manifest](reference/sources.json) records request URLs and individual hashes from [Yahoo Finance](https://finance.yahoo.com/quote/GFNORTEO.MX/history/) for 33 local stocks plus the [IPC price index](https://finance.yahoo.com/quote/%5EMXX/history/). The archive was collected December 26, 2026 through the prior calendar day. Queries start in 2016. Analysis begins January 2, 2018 and spans 2,259 IPC sessions through December 24, 2026. The first year supplies warm-up observations. The dataset includes 409 stock-date distribution amounts and 1,936 flagged stock bars or gaps. A second download produced identical parsed prices, payouts and calendars.

These seven research buckets reflect economic exposure. [BMV’s classification](https://www.bmv.com.mx/es/mercados/clasificacion) and [iShares MSCI Mexico holdings](https://www.ishares.com/us/products/239670/ishares-msci-mexico-etf-eww) provide context. The portfolio uses a hand-defined universe with a separate food-retail bucket and a broad staples and personal-care bucket. Historical index membership is unavailable in the downloaded price files.

| Group | Local securities considered |
|---|---|
| Industrials and transport | ASURB, GAPB, OMAB, VOLARA, GCARSOA1, AGUA |
| Financials | GFNORTEO, BBAJIOO, GFINBURO, BOLSAA, GENTERA, Q |
| Materials | CEMEXCPO, GCC, CMOCTEZ |
| Staples and personal care | AC, KOFUBL, BIMBOA, GRUMAB, CUERVO, FEMSAUBD, KIMBERA, LABB |
| Food retail | WALMEX, CHDRAUIB, SORIANAB, FRAGUAB |
| Discretionary | ALSEA, LIVEPOLC-1, AGUILASCPO |
| Communication | AMXB, MEGACPO, TLEVISACPO |

The [universe table](reference/universe.csv) gives each first and last valid observation. Examples of exclusions include GMEXICOB and LACOMERUBC with splits or share adjustments, and ORBIA, PINFRA, PE&OLES and VESTA with inconsistencies between vendor distributions and price adjustments. Excluding stocks based on whole-history data quality can introduce selection bias. No missing predecessor returns or reconstructed corporate actions were inserted.

AMXB is restricted to the period after the [March 2023 conversion](https://www.sec.gov/Archives/edgar/data/1129137/000129281423000954/amx20230316_6k.htm). Its first valid quote in this archive is September 1, 2023. TLEVISACPO restarts on March 1, 2024 following the [Ollamani distribution](https://www.sec.gov/Archives/edgar/data/912892/000110465924025012/tm246149d1_6k.htm). KOFUBL starts on April 11, 2019 with the [new share structure](https://www.sec.gov/Archives/edgar/data/910631/000129281419001292/kof20190411_6k.htm). A stock must accumulate enough fresh observations before scoring.

The parser checks currency, ticker, timezone, session ordering, price ranges, volume, cash adjustments and continuity. It fails on an in-window split, a price break above 45% including distributions, or a mismatch above 20 bp of the previous price between implied and explicit cash. It requires at least 80% coverage on the final IPC day. A valid closing price advances the log wealth index by `log((close + accumulated distributions) / previous valid close)`. Fitting excludes nonconsecutive returns. Adjusted prices serve only as consistency checks. The strategy never substitutes a stale price for an opening fill.

### Signal

The hypothesis follows the residual-reversal approach described in [Avellaneda and Lee](https://math.nyu.edu/~avellane/AvellanedaLeeStatArb20090616.pdf). This implementation uses a Mexican market regression and explicit portfolio constraints. Its performance must be tested locally.

1. At the first session close of each period and every five IPC sessions thereafter, compute a 5-session shock. Before that interval, fit a single-stock daily log-return regression with an intercept on IPC log price returns over the prior 126 sessions. Require 110 valid consecutive-day observations. The fit excludes all five signal returns.
2. Subtract five times the fitted intercept and beta times the IPC log change from the stock’s 5-session log total return. Divide by residual standard error times √5. Reverse the sign and clip to [−3, 3]. Positive values favor long exposures and negative values favor shorts. Constraints can reverse individual signs.
3. Require a valid shock path, absolute daily log moves no greater than 12%, a daily residual standard error of 0.4% to 6.5%, beta between −0.5 and 2.5, and data at the 126- and 21-session lags. Require at least 19 valid days in the last 20 and median daily turnover of MXN 10 million or more, calculated as close times volume.
4. Use the same available cross-section to standardize intermediate momentum from session −126 to −21, log residual volatility and log median turnover. Turnover proxies liquidity. It cannot measure market capitalization. The controls omit direct size, valuation, rate and exchange-rate factors.
5. Compute a separate after-the-fact Spearman diagnostic on scores and next-open to next-rebalance-open total returns, requiring ten complete stocks. The calculation includes distributions earned by initial inventory. It is never consumed by the trading engine. See [forward diagnostics](reference/diagnostics.csv).

### Neutral allocation

Let `s` denote the reversal score, `h` each current weight and `r` the squared ratio of stock residual volatility to cross-sectional median volatility, clipped to [0.5, 3]. Normalize `s / √r` to an absolute weight sum of 0.8 to obtain unconstrained weights `a`. A liquidity penalty `p` equals 0.65 times `√(50 million / median turnover)`, with the square root clipped to [0.5, 2].

The continuous allocation minimizes

```text
Σᵢ  rᵢ (wᵢ − aᵢ)² + pᵢ (wᵢ − hᵢ)²
subject to  X w = 0
```

The rows of X are sector membership indicators, rolling market betas and the three standardized style variables. Neutrality in every sector implies zero net peso exposure. A weighted projection with two orthogonalization passes handles redundant constraints. The solver checks its residuals. Any banned name assigned a negative weight is removed and the system solved again until feasible. A minimum of 14 active candidates, four sector groups and four unconstrained directions is required.

Scale the entire result down uniformly to meet 80% gross, 7% per stock and 0.5% of median daily peso turnover per **position**. This cap can reduce the entire portfolio for a large account. A change from a long to a short can trade twice the single-position limit. Truncate share quantities toward zero at signal prices. Reject a rounded basket if absolute net or sector drift exceeds 1% of NAV, beta exceeds 0.015 or a style exposure exceeds 0.02. The optional `--gate` requires 25% of the modeled reversal weighted by the proposed positions to cover the estimated incremental cost of entering and closing the basket relative to immediate liquidation, plus borrowing over 1.5 calendar days per review session. The 25% fraction is a scenario assumption.

Continuous constraints held to numerical precision. Integer shares, price moves and unfilled tickets create imbalances. The dashboard reports both rounded targets and daily marked exposures using the latest applicable rebalance loadings. Realized beta is an additional time-series regression with intercept. Neither measure guarantees neutrality to future shocks.

### Order timing, P&L and risk

- The close determines quantities. The following valid daily open is a proxy for each scheduled execution. Orders crossing zero use a closing ticket and a new entry ticket. A missing quote causes the requested change to fail independently. Any remaining basket then receives a liquidation instruction for the following session. Deferred exits are retried. The model observes full-bar validity retrospectively, which may be optimistic. It cannot observe auction queues, trade-by-trade liquidity, partial fills or market impact.
- Marked P&L by name equals prior shares times close-to-close movement plus the signed change times open-to-close movement, plus net distributions, less commission, impact and stock loan. Ex-date ownership is based on the preceding close. Long shares accrue cash and shorts owe a [payment in lieu](https://www.interactivebrokers.com/support/faq/content/payment-lieu-pil-interest-dividends-35792792). When a held stock has no valid mark, its prior price is reduced by that day’s cash amount. Stale positions are flagged.
- Apply [IBKR’s published Mexico fixed commission](https://www.interactivebrokers.com/en/pricing/commissions-stocks.php) of 0.10% of adverse execution value, with a minimum of MXN 60 **per order**. Add 8 bp each way for combined spread and slippage. Borrow is modeled at 8% annualized on 105% of the last marked short value, multiplied by elapsed calendar days divided by 360. The [broker’s fee methodology](https://ibkrguides.com/reportingreference/reportguide/borrowfeedetails.htm) informs the day count. The assumed borrowing rate and collateral factor are scenarios. Trade-date accrual approximates settlement.
- The baseline uses zero tax, interest, funding charge and short rebate. It assumes fully funded longs, separate short proceeds and sufficient collateral. It applies today’s brokerage schedule retrospectively. The stress scenario uses 20 bp execution, 20% annual borrow, 16% tax on commissions and 10% on long cash distributions. These are sensitivity inputs and do not establish account-specific tax treatment.
- Short availability is hypothetical. The [IBKR Mexico shortable screen](https://investors.interactivebrokers.com/en/index.php?asset=&cntry=mexico&f=4587&ib_entity=ir&ln=&tag=Mexico) dated December 25, 2026 was used for a separate exact-symbol screen. That run denies shorts in SORIANAB, LIVEPOLC-1, TLEVISACPO and AGUILASCPO because of absent or differently formatted tickers. A symbol match cannot confirm quantities, prior availability, loan price or recalls. [BMV’s trading manual](https://bmv.com.mx/docs-pub/MARCO_NORMATIVO/CTEN_MERMO/20261201_V1.98_Suspensi%C3%B3n_Reinicio_de_Cotizaciones_.pdf#page=18) describes short-sale instructions and price restrictions that daily bars cannot reproduce.
- At every close, force an exit on gross above 105% of equity, absolute net above 10%, single-sector net above 8%, single-name exposure above 11.5%, or absolute estimated beta above 0.12. A 12% marked-equity drawdown or missing position marks on two consecutive sessions halts trading for the remainder of the period. Liquidation still requires a subsequent tradable price. December 15 of the final development and validation years begins a scheduled wind-down. Pending entry baskets are canceled and exits are queued at the close.
- Evaluation continues through the archive cutoff, including cash after a halt. Open positions in alternative runs receive a liquidation reserve. The chart uses liquidation equity throughout. Return volatility and Sharpe use daily changes with a terminal reserve adjustment, zero cash rate and 252 sessions per year. The reported Newey–West t statistic uses five lags and Bartlett weights. An insolvent alternative is listed with its failure date and no return. A baseline insolvency fails the run.

## Audit and deployment boundary

[Stock attribution](reference/contributions.csv) · [Settings](reference/settings.json) · [Research checks](reference/readiness.json)

The private working outputs in `reports/mxfactor/` include stock history in `holdings.csv`, order records in `fills.csv`, targets in `decisions.csv`, model inputs in `signals.csv`, the daily ledger in `daily.csv`, the alternative path in `shadow.csv` and file digests in `manifest.json`.

The internal research criteria require an evaluation window, at least 52 rebalances, a positive net result, profitability without the best stock, a positive lower bootstrap bound, profitability under execution stress, no halt or missing fills, and realized active beta below 0.10 in absolute value. The baseline passed three of eight. Removing the best name is an arithmetic concentration diagnostic. A passing result would only qualify for forward paper review.

Any reconsideration should begin with independently verified commission and locate terms, contemporaneous quote and auction histories, point-in-time membership and corporate actions, followed by new observations collected under frozen rules. A live implementation would also require margin, settlement, broker reconciliation, recall management and partial-fill controls. The public-data results do not justify capital deployment.
