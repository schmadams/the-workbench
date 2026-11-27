# Advanced model spec: a large machine-learning model for the US 500 book

27 Nov 2026 · draft for Sam · status: proposal, nothing built

## 1. Purpose, and the honest starting point

The aim is a model far more capable than the hand-built ones in the handover (HAR, GARCH, momentum, a small regime
model): one that learns structure from many inputs at once and gives Claude sharper, calibrated numbers.

The constraint is data, not model size. The US 500 alone gives about 2,500 daily sessions in ten years. A deep network
has tens of thousands to millions of parameters; fitted on 2,500 noisy points it memorises the past and fails out of
sample. The handover says the same: "daily index data has long history but little signal, so flexible models overfit."

So "big and powerful" has to come from three things, in this order:

1. **More data per decision**: many related markets (a panel), intraday bars, and the option and sentiment data we
   now collect daily. This is what makes a large model trainable at all.
2. **Targets with real signal**: volatility, tail risk and event moves are forecastable; next-day direction on a major
   index barely is. The model's capacity goes where the signal is.
3. **A validation protocol strict enough that a big model can't fool us**: this matters more than the architecture.

A large model earns its place only by beating the simple models out of sample, after costs, under the protocol in
section 5. If it doesn't, it's dropped, as the handover requires of every model.

**The bar it must clear today** (walk-forward, Dec 2019 to Nov 2026, QLIKE, lower is better):

| Horizon | Best EWMA | HAR | HAR + VIX (current best) |
|---|---|---|---|
| Next day | 0.427 | 0.324 | **0.296** |
| Next week | 0.321 | 0.244 | **0.204** |

## 2. What the model predicts

Ranked by how much signal we expect. One shared model with several output heads, so each head benefits from what the
others learn.

| Head | Output | Why | Used by |
|---|---|---|---|
| Volatility | Distribution of next-day and next-week realised variance (quantiles) | Strongest signal; drives sizing and stops | Risk layer, Claude |
| Tail risk | Probability of a move beyond 2 and 3 forecast sigmas, each direction, next day and week | Gap and stop risk; when to hedge with puts | Risk layer, options choice |
| Event moves | Expected absolute move on FOMC, CPI, payrolls and mega-cap earnings days | Cut size before events, or hold through | Claude, risk layer |
| Regime | Probabilities over a few states (calm trend, choppy, stress, recovery) | Context for every call | Claude |
| Implied vs forecast vol | Forecast realised vol over each option tenor minus implied vol from our option snapshots | The core of a vol trade | Options decisions (once enough history) |
| Direction | Probability next-week return > 0, with meta-labelling (section 4) | Weak signal, kept at low weight | Claude, benchmark |

Every head reports calibrated probabilities or quantiles plus its recent out-of-sample hit rate, so Claude can weight
it, and the mechanical benchmark uses the same numbers.

## 3. Data

### What we have now
- US 500 daily bars, Nov 2016 onwards, with closing spread (IG)
- VIX daily, 1990 onwards (Cboe)
- Client sentiment and US 500 option quotes, collected daily from 27 Nov 2026

### What a large model needs

| Data | Source | Cost | Why | Notes |
|---|---|---|---|---|
| **Market panel**: 30-60 liquid markets, daily, 10 years. Global indices (FTSE, Germany 40, Nikkei, Nasdaq, Russell), FX majors, gold, oil, US Treasury futures | IG history endpoint, same as the US 500 | Free; ~3,100 points per market, so ~3 markets a week inside the 10,000-point weekly allowance | Turns 2,500 training rows into 100,000+; cross-asset stress leads equity vol | A one-off backfill over 10-20 weeks, then a few points per market per day in the collector |
| **Vol surface proxies**: VIX9D, VIX3M, VIX6M, VVIX, SKEW, VIX futures term structure | Cboe free daily CSVs, same as the VIX | Free | The VIX term structure and vol-of-vol are among the best predictors of future vol | Confirm each file still exists and its columns |
| **Rates and credit**: Treasury yields, curve slope, fed funds, credit spreads | FRED | Free | Macro regime and stress | Some FRED credit series have shortened history under licence; check each |
| **Intraday US 500**: hourly bars | IG history endpoint | ~6,000 points per year of hourly bars, so roughly a year of history per week of allowance | Better realised-vol targets; overnight vs session behaviour | How far back IG's intraday history goes is unverified; check before planning around it |
| **Event calendar**: FOMC, CPI, payrolls, mega-cap earnings, with history | Fed and BLS release schedules; calendar provider still to choose | Free | Event heads, and as features | Backfilled by hand for history |
| **Our own snapshots**: option quotes, sentiment | The daily collector | Free | Implied-vol and positioning heads | Unusable for training until roughly 12-18 months exist |

Storage stays SQLite until it doesn't fit. A 60-market daily panel is ~200,000 rows, well within SQLite. Hourly bars
and feature tables may outgrow it; if so, features move to Parquet files queried with DuckDB. Raw IG and Cboe replies
stay in the raw layer either way.

## 4. Model ladder

Each rung must beat the one below it out of sample before the next is built.

### Rung 0: the current models (built)
EWMA, HAR, HAR+VIX, GJR-GARCH. The benchmark for everything above.

### Rung 1: gradient-boosted trees on engineered features (the first "ML" model)
- **Model**: LightGBM, one model per head, quantile or binary objectives.
- **Features** (a few hundred, all computed only from data up to the origin day): HAR-style realised vol at several
  windows, range estimators, VIX level, change and term-structure slope, VIX minus realised vol, momentum and
  drawdown at several lookbacks, cross-asset vol and correlation, rates and credit changes, days to next event by
  type, day of week, and month-end flags.
- **Why first**: boosted trees are the strongest well-understood model on tabular data of this size, train in seconds
  on a CPU, and show which features matter. Most practical gains over HAR are likely to come here.
- **Size**: about 10^4 to 10^5 effective parameters across trees, with strong regularisation (shallow trees, early
  stopping inside the training window only).

### Rung 2: a global deep sequence model (the "big" model)
- **Model**: a transformer over time series, in the style of the Temporal Fusion Transformer or PatchTST, trained
  **globally across the whole market panel** (every market's history is training data), then fine-tuned on the
  US 500. Inputs: the last 1-2 years of daily features per market, plus known-future inputs (event dates, calendar).
  Outputs: the quantile and probability heads in section 2.
- **Why global**: a model that learns how volatility behaves across 50 markets has seen dozens of crashes, rate shocks
  and calm spells, where the US 500 alone has a handful. This is what makes a deep model viable here.
- **Size**: about 1-10 million parameters. Small by deep-learning standards and deliberately so: data, not compute,
  is the limit.
- **Pretrained option**: compare against a pretrained time-series foundation model (for example Chronos or TimesFM),
  fine-tuned on our panel. If it matches our own transformer, it saves the build.
- **Regime head**: a learned embedding clustered into a few states, compared against a small hidden Markov model.

### Rung 3: combination and meta-labelling
- **Stacking**: a simple, regularised combination of the rung 0-2 forecasts, fitted walk-forward. Ensembles almost
  always beat their best member for vol.
- **Meta-labelling** for direction (López de Prado): a primary signal such as momentum proposes a side; a second
  model predicts whether that bet will pay after costs, and that probability sets the size. This keeps the direction
  model's job narrow, which suits the weak signal.

## 5. Validation protocol

This section decides whether any of the above can be trusted. It is fixed before any model is fitted.

1. **Frozen holdout.** The last 12 months of data are locked away. No model, feature or setting sees them until a
   final, one-time test at the end of each rung. A model that fails there is not retuned on it.
2. **Purged, embargoed walk-forward.** Training rows whose target overlaps the test period are removed (purging),
   and a gap of a few days follows each training window (embargo), so multi-day targets can't leak.
3. **Nested tuning.** Hyperparameters are chosen inside each training window only, never on the test block.
4. **Experiment log.** Every run, including the failures, is recorded with its settings and score. Reported results
   are adjusted for the number of trials: deflated Sharpe ratio and probability of backtest overfitting for trading
   results, and a model-confidence-set test across the vol models.
5. **Costs and the real book.** Trading results include spread, overnight funding and dividend adjustments, IG's
   minimum size, and the risk layer's limits. A forecast improvement that doesn't survive this isn't counted.
6. **Calibration checks.** Quantile coverage (an 80% interval should contain 80%), probability calibration curves,
   and stability by year and by regime, not just one overall number.
7. **Same scoring as today.** QLIKE for vol, as in `vol_evaluation.py`, so every rung is compared on one scale.
8. **Leakage tests in code.** Each model gets the test already used for HAR and GARCH: change the future, and past
   forecasts must not move.

## 6. How it fits the system

- The model writes its outputs to `market.db` each day after the collector, versioned by model ID.
- Claude's input pack gains a section with each head's output and recent out-of-sample hit rate. Claude weighs it like
  any other model; the risk layer uses the vol and tail heads directly for sizing caps.
- The mechanical benchmark book uses the same outputs, so we can tell whether Claude adds value over the model.
- Model versions are frozen during paper trading, like the prompt.

## 7. Infrastructure and compute

| Need | Choice | Notes |
|---|---|---|
| Rung 1 training | Local CPU | LightGBM trains in seconds to minutes |
| Rung 2 training | Rented GPU, by the hour (RunPod, Lambda, Colab Pro) | A few GPU-hours per full walk-forward; Railway has no GPUs |
| Inference | Railway CPU | A small transformer forecasts in milliseconds |
| Experiment tracking | MLflow, file-based, in `data/` | Records every run for the trial-count adjustments in section 5 |
| Reproducibility | Dataset snapshot hash, code commit and random seed stored with every result | |
| Libraries | lightgbm, pytorch, a time-series library (for example pytorch-forecasting or neuralforecast), mlflow | Check each against Windows Application Control, as pandas needed |

Rough monthly cost while building rung 2: tens of pounds of GPU time.

## 8. Phases and gates

| Phase | Work | Gate |
|---|---|---|
| A. Data expansion | Panel backfill (10-20 weeks of allowance), Cboe vol indices, FRED series, event history, collector additions | Clean panel, collector extended, no gaps unexplained |
| B. Feature store | Point-in-time feature tables with leakage tests | Every feature reproducible from raw, leakage tests pass |
| C. Rung 1 (boosted trees) | Vol and tail heads first, then the rest | Beats HAR+VIX on QLIKE with DM below -2, in walk-forward and then on the frozen holdout |
| D. Rung 2 (global transformer) | Panel pretraining, US 500 fine-tuning, foundation-model comparison | Beats rung 1 on the same terms |
| E. Rung 3 (stacking, meta-labelling) | Combination and sizing | Improves cost-adjusted, trial-adjusted results over the best single model |
| F. Integration | Daily inference, input pack, benchmark book | Runs two weeks unattended alongside the collector |

Phase A can start now and run in the background while other work continues, because the IG allowance, not effort, is
what limits it. Rungs 1 and 2 don't block the rest of the roadmap (ledger, decision engine, paper trading); the simple
models can carry paper trading while the large model is built.

## 9. Risks

- **Overfitting despite the protocol.** Mitigated by the frozen holdout, trial counting and the rule that a model
  failing its gate is dropped, not tweaked.
- **Non-stationarity.** Markets change; a model fitted on 2016-2025 may not hold. Walk-forward refits and per-year
  stability checks show how fast it decays.
- **Less transparency for Claude.** A large model's output is harder to reason about than "HAR says 18% vol". Each
  head reports its recent hit rate and the top features behind the forecast (from SHAP values for rung 1).
- **Complexity cost.** More code, compute and things to break. Each rung is optional: if rung 1 matches rung 2, rung 2
  is not deployed.
- **Data licences.** Free sources can change terms or disappear (as some FRED series have). The raw layer keeps what
  we've already pulled.

## 10. Decisions for Sam

1. **Which markets join the panel?** Proposal: 10 major indices, 8 FX majors, gold, oil, and US 2-year and 10-year
   Treasury futures to start (about 22 markets, about 7 weeks of allowance).
2. **Start phase A now?** It runs in the background and nothing else waits on it.
3. **GPU spend** for rung 2, when we get there: a monthly cap.
4. **Holdout length**: 12 months proposed. Longer is a sterner test but leaves less data for training.
