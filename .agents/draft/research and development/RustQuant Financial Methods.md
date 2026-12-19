# Research Note — RustQuant Financial Methods

Status: Future reference
Subsystems: Spectra, Forge Lab
Reference: https://github.com/avhz/RustQuant

## Intent

Study RustQuant for financial formulas, numerical methods and validation ideas. No fork or integration is planned.

Implement useful methods within MarketForge’s canonical contracts and intended computational architecture. Parallel scheduling, reusable intermediates and dataset alignment remain MarketForge responsibilities.

## Methods to investigate

| Area | Candidate methods | Potential application |
| --- | --- | --- |
| Option sensitivities | Delta, gamma, vega, theta, rho, vanna, charm, vomma, speed, colour, zomma, ultima | Options features, sensitivity analysis and exposure decomposition |
| Implied volatility | Inversion of option pricing formulas | Implied volatility surfaces, skew and term structure |
| Option valuation | Black–Scholes–Merton, Asian, barrier, binary, lookback, finite differences, Longstaff–Schwartz | Reference valuations and derivative research |
| Stochastic volatility | Heston, SABR | Calibration, volatility dynamics and synthetic scenarios |
| Mean reversion | Ornstein–Uhlenbeck and fractional OU | Parameter estimation, persistence and synthetic validation |
| Price processes | GBM, arithmetic Brownian motion, Brownian bridges, Merton jump diffusion, CEV | Controlled datasets for testing financial estimators |
| Interest rates | CIR, Vasicek extensions, Hull–White, Ho–Lee, Black–Derman–Toy | Future rates and fixed-income research |
| Curve models | Interpolation, curve shifts, Nelson–Siegel–Svensson | Term-structure features and scenario analysis |
| Performance evaluation | Sharpe, Sortino, Treynor, Burke, Jensen’s alpha, return on VaR | Research and backtest diagnostics |
| Numerical primitives | Automatic differentiation, integration, root finding, optimization, FFT | Sensitivities, calibration and estimator implementation |

## Implementation considerations

- Distinguish observed features, calibrated parameters, theoretical valuations and simulated observations.
- Define units, conventions, assumptions and valid input domains for every method.
- Account for instrument-specific settlement, exercise, funding and valuation conventions.
- Reuse shared computations across related outputs, such as Greeks derived from common pricing intermediates.
- Support batch and incremental computation where mathematically appropriate.
- Preserve calibration provenance, observation timestamps and information availability.
- Treat calibration as a separate computation with explicit convergence and failure reporting.

## Validation

RustQuant can provide a comparison implementation after its conventions are reconciled with MarketForge’s.

Validate against independent references and mathematical properties, including:

- Put–call parity and pricing bounds.
- Analytical Greeks versus numerical differentiation.
- Implied-volatility inversion round trips.
- Limiting cases and behaviour near expiry.
- Monte Carlo convergence and uncertainty.
- Parameter recovery from synthetic datasets with known dynamics.

Source inspection confirmed the presence of the listed APIs and modules. Numerical correctness and completeness have not been independently established.

If implementation code is reused later, review and preserve the applicable license notices.

## Priority

Retain for future options, volatility and model-based feature research. Revisit when these areas enter the active roadmap.
