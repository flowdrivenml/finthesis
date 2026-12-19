# Generalized Labeling and Prediction Research

Status: Research draft
Target: Lab
Priority: High

## Motivation

Prediction quality depends on target construction, sampling domain, prediction horizon and economic execution assumptions.

Develop an independent labeling and experimental framework supporting deterministic research, statistical models and future PyTorch experiments.

## 1. Generalized target construction

Decouple prediction horizon from smoothing length.

Define:

M(t, k) = mean(m[t-k+1 : t+1])

R(t, h, k) = (M(t+h, k) − M(t, k)) / M(t, k)

Where:

- m is the reference price.
- k is the smoothing length.
- h is the prediction horizon.

Support independently configurable parameters:

- Reference price: mid-price, microprice, VWAP, executable price.
- Smoothing: none, SMA, EMA, median.
- Horizon: physical time, events, volume, notional, liquidity.
- Threshold: fixed, volatility-adjusted, spread-adjusted, execution-aware.
- Target: direction, magnitude, probability, duration.

## 2. Economic labeling

Investigate classification based on economically meaningful price movements.

Positive: R > C_long + δ
Negative: R < −C_short − δ
Neutral: otherwise

Cost estimates may incorporate:

- Bid-ask spread
- Maker and taker fees
- Expected slippage
- Market impact
- Execution latency
- Position size
- Fill probability
- Funding and carrying costs

Distinguish estimated costs available at decision time from realized future execution outcomes.

Investigate policy-specific labels for passive, aggressive and hybrid execution strategies.

## 3. Alternative prediction targets

- Future return
- Maximum favorable excursion
- Maximum adverse excursion
- Time to price movement
- Barrier crossing probability
- Volatility expansion
- Liquidity withdrawal
- Spread expansion
- Regime transition
- Order fill probability
- Expected execution shortfall

## 4. Spatial-temporal research

Separate market structure from its temporal evolution.

Spatial inputs:

- Order book geometry
- Liquidity distribution
- Depth imbalance
- Spread
- Liquidity concentration

Temporal inputs:

- Feature velocity and acceleration
- Persistence
- Replenishment dynamics
- Recurrence statistics
- Cross-clock divergence

Investigate nonlinear interactions between spatial and temporal representations.

## 5. Experimental progression

Establish progressively complex baselines:

1. Deterministic mathematical rules.
2. Logistic and linear regression.
3. Gradient boosting.
4. Multilayer perceptrons.
5. Temporal convolutional networks.
6. Dual-attention Transformers.

Introduce complexity only when supported by measurable incremental out-of-sample performance.

## 6. Multi-clock experiments

Evaluate identical feature sets and prediction models across alternative sampling domains.

Independently configure observation clocks and prediction horizons.

Investigate whether simultaneous representations across physical, event, volume and liquidity time improve predictive information.

## 7. Validation requirements

- Chronological walk-forward validation.
- Purging of overlapping label intervals across splits.
- Training-only calibration of normalization and thresholds.
- Explicit prevention of future information leakage.
- Cross-instrument and cross-exchange evaluation.
- Regime-stratified performance evaluation.
- Feature ablation.
- Multiple random seeds.
- Dependence-aware statistical inference.
- Versioned experiment specifications.

Evaluate both predictive and economic performance.

Classification metrics alone are insufficient. Include realized net returns, turnover, drawdown, execution quality, capacity and sensitivity to transaction costs.

Final evaluation should use MarketForge historical replay and execution models.

## References

- https://github.com/LeonardoBerti00/TLOB
- https://arxiv.org/abs/2502.15757
- https://github.com/convergentist/tarel-rs
- https://github.com/convergentist/takens-rs
