# Additional Microstructure Research Directions

Status: Research draft
Target: Spectra, Lab, Simulation

## 1. Adaptive Normalization — Spectra

Investigate normalization across temporal and spatial dimensions independently.

- Rolling and robust Z-scores.
- Percentile and volatility scaling.
- Cross-sectional normalization.
- Bilinear spatial-temporal normalization.
- Regime-conditioned normalization.

Preserve economically meaningful absolute quantities alongside normalized representations.

Reference: https://github.com/LeonardoBerti00/Data-Normalization-for-Bilinear-Structures-in-High-Frequency-Financial-Time-series-BiN-TABL

## 2. Multi-Horizon Forecasting — Lab

Construct simultaneous prediction targets across multiple horizons and market clocks.

Investigate combinations of physical time, trade count, volume, notional and liquidity-based horizons.

Research objectives:

- Signal persistence and decay.
- Optimal holding periods.
- Momentum and reversal transitions.
- Entry and exit timing.
- Adverse and favorable excursions.
- Cross-clock predictive consistency.

Applicable to deterministic algorithms, statistical research and machine learning.

Reference: https://github.com/LeonardoBerti00/Multi-Horizon-Forecasting-for-Limit-Order-Books

## 3. Counterfactual Market Simulation — Long-Term Research

Investigate conditional generation of market events and interarrival times given historical context, current order book state and simulated participant actions.

Potential applications:

- Interactive market simulation.
- Endogenous market impact.
- Synthetic liquidity stress scenarios.
- Execution algorithm optimization.
- Strategy capacity estimation.
- Rare-event generation.

Explore generative models, diffusion models and agent-based simulation.

Maintain historical replay as an independent validation baseline. Statistical realism does not establish causal validity under trading interventions.

Reference: https://github.com/LeonardoBerti00/DeepMarket
