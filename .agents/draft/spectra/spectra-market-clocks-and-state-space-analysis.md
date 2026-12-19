# Market Clocks and State-Space Analysis

Status: Research draft
Target: Spectra
Priority: High

## Motivation

Physical time provides a uniform temporal coordinate despite highly nonuniform market activity. Alternative sampling domains may expose structural relationships obscured by conventional time-based aggregation.

Investigate generalized market clocks, multidimensional market representations and recurrence analysis as composable mathematical primitives.

## 1. Generalized market clocks

Define sampling boundaries through cumulative activity:

τₖ₊₁ = inf { t > τₖ | Σ f(eᵢ) ≥ θ }

Candidate clocks:

- Physical time
- Event count
- Trade count
- Executed volume
- Executed notional
- Order flow imbalance
- Accumulated price variation
- Liquidity turnover
- Information-theoretic surprisal

Support interchangeable sampling domains for candlesticks, indicators, trendlines and market state observations.

Investigate simultaneous multi-clock analysis and divergence between clock progression rates.

Example hypothesis: accelerating order book activity combined with stagnant executed volume and declining visible liquidity may indicate structural instability.

## 2. Market state representation

Represent market observations as multidimensional vectors composed of independently configurable features.

Candidate representations:

- Mid-relative price offsets in basis points
- Normalized and absolute liquidity distributions
- Bid/ask depth imbalance
- Order book slope and curvature
- Liquidity concentration and gaps
- Order flow imbalance
- Trade intensity
- Spread and microprice displacement
- Realized volatility

Separate spatial structure from temporal evolution.

Investigate feature velocity, acceleration, persistence, migration and replenishment dynamics.

## 3. Distance and similarity primitives

Investigate reusable distance functions:

- Euclidean
- Manhattan
- Mahalanobis
- Cosine
- Wasserstein
- Jensen-Shannon
- Hellinger
- Dynamic Time Warping

For liquidity transport, represent order book depth as discrete measures over price coordinates. Preserve absolute liquidity changes where relevant through separate features or unbalanced optimal transport.

## 4. Recurrence Quantification Analysis

Construct pairwise distance matrices:

Dᵢⱼ = d(Xᵢ, Xⱼ)

Construct recurrence matrices:

Rᵢⱼ = 1[Dᵢⱼ ≤ ε] · 1[|i − j| > w]

Investigate:

- Recurrence rate
- Determinism
- Laminarity
- Trapping time
- Diagonal length entropy
- Divergence
- Recurrence threshold
- Cross-recurrence
- Joint recurrence

Support fixed-distance and adaptive recurrence-rate thresholds.

Account explicitly for temporal dependence, repeated observations, unattainable recurrence rates and degenerate matrices.

## 5. Experimental extensions

Investigate persistent homology, persistence entropy and topological distances using shared market state and distance infrastructure.

Potential applications:

- Liquidity regime transitions
- Consolidation and breakout detection
- Repeating order flow structures
- Cross-exchange synchronization
- Structural instability
- Strategy degradation detection

## Engineering considerations

- Deterministic historical and live equivalence.
- Independence from physical storage partitions.
- Explicit warmup and missing-data semantics.
- Causal normalization and calibration.
- Bounded rolling state.
- Incremental distance updates where feasible.
- Independent, composable mathematical components.
- No mandatory machine learning dependencies.

Validate incremental information against simpler statistical baselines before production implementation.

## References

- https://github.com/convergentist/tarel-rs
- https://github.com/convergentist/takens-rs
- https://github.com/LeonardoBerti00/TLOB
- https://github.com/nathaniel-brodetsky/topological-regime-detector

References serve as conceptual research material. Independent implementation and mathematical verification are required.
