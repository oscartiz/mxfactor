# MXFactor

A factor-neutral backtest of short-term reversal in 33 Mexican equities. The portfolio targets zero net exposure to seven economic groups, IPC beta, momentum, residual volatility and trading liquidity. The event-driven simulator tracks individual orders, short borrowing, dividends and risk stops in Mexican pesos.

**The strategy lost 12.23% after costs in the 2024–2026 evaluation.** On MXN 1 million, the book earned MXN 38,073 before costs and paid MXN 160,356 in modeled expenses. The drawdown stop triggered on January 24, 2025. The strategy stayed in cash after the following session’s liquidation.

![After-cost cumulative returns, with a 12.23% loss under the drawdown stop and a 37.21% loss without it](reference/returns.svg)

[Research and assumptions](RESEARCH.md) · [All 54 portfolio runs](reference/scenarios.csv) · [Results by period](reference/summary.csv) · [Application download](https://github.com/oscartiz/mxfactor/releases/latest)

## Why it lost money

The portfolio had a realized IPC beta of −0.0024 on evaluation days with exposure or trading. Market exposure was small. Order costs were large. Of 2,109 filled orders, 2,105 incurred the MXN 60 minimum under the [IBKR Mexico commission schedule](https://www.interactivebrokers.com/en/pricing/commissions-stocks.php). The baseline assumes 8 basis points of adverse execution per order and 8% annual borrow.

| Evaluation scenario | Cumulative return |
|---|---:|
| Base case | −12.23% |
| No minimum commission | −10.10% |
| MXN 10 million starting balance | −6.46% |
| Require modeled reversal to cover costs | −3.07% |
| Hypothetical 3 bp commission, no minimum, 3 bp execution and 3% annual borrow | +0.33% |
| Same terms with 4 bp execution | −0.36% |

Each scenario replays sizing and risk controls. The [fixed-order comparison](reference/repricing.csv) instead keeps the same dates and quantities. The positive low-cost scenario lost 3.18% in validation. Historical locates, executable spreads and simultaneous fills are unverified. This is retrospective research with a selected universe and survivorship bias. **Live trading is disabled.**

## Run the study

Use Python 3.10 or newer with zlib and the IANA time zone database for America/Mexico_City. The engine uses only the standard library. No API key or broker login is required.

```sh
git clone https://github.com/oscartiz/mxfactor.git
cd mxfactor
python3 -m unittest tests.test_mxfactor_model tests.test_public_mxfactor
python3 -m mxfactor refresh --through 2026-12-25
python3 -m mxfactor run
python3 -m mxfactor verify
```

Open `reports/mxfactor/index.html` locally. Change periods, compare the drawdown stop with continued trading, and adjust four cost inputs to reprice the same orders. The report includes position attribution, exposure drift, sector constraints and an audit trail. A `NO_GO` verdict means the model failed the research checks. A nonzero process exit means the command failed.

**Data availability.** Only `refresh` accesses the network. The [reference manifest](reference/sources.json) lists the public Yahoo Finance requests and content hashes. December 25 was the query cutoff and December 24 was the final trading day. Archive files remain local. Only access data you are authorized to use. Provider revisions, rate limits, incomplete histories or new corporate actions can change results or trigger validation errors.

For a newer run, choose a fresh archive name and output directory. The downloader refuses to replace an existing archive.

```sh
python3 -m mxfactor refresh --data snapshots/new.zip
python3 -m mxfactor run --data snapshots/new.zip --out runs/new
python3 -m mxfactor scan --data snapshots/new.zip
```

The scanner reconstructs hypothetical inventory from the start of the selected period. It does not connect to a brokerage account. The historical risk halt persists for the rest of its period. See [the runbook](RESEARCH.md#reproduce-the-study) for custom costs, historical replay and test details.

## Verify or build the application

```sh
python3 -m unittest discover -s tests
python3 tools/build.py
python3 -I dist/mxfactor.pyz --help
```

Eight tests run without a download. The 12 additional checks use the local reference archive and baseline reports created above. They include independent reconciliation of all 5,159 fills across 2,008 sessions. A newer data vintage may differ from the original reference assertions. The study was tested on macOS with Python 3.14.6.

The [release](https://github.com/oscartiz/mxfactor/releases/latest) includes a self-contained Python zip application and SHA-256 checksum. With the application, use `python3 mxfactor.pyz` in place of `python3 -m mxfactor`. You still need to obtain market data locally.

## Repository map

| File | Responsibility |
|---|---|
| [market.py](mxfactor/market.py) and [data.py](mxfactor/data.py) | Public chart requests, corporate actions, quality filters and snapshots |
| [model.py](mxfactor/model.py) | Lagged regressions, constrained allocation, liquidity caps and integer shares |
| [engine.py](mxfactor/engine.py) | Signed positions, execution timing, funding assumptions and halts |
| [research.py](mxfactor/research.py) | Scenario simulations, inference and attribution |
| [report.html](mxfactor/report.html) | Offline dashboard template |
| [reference/](reference/) | Derived research results and source metadata |
| [tests/](tests/) | Synthetic and historical validation |
