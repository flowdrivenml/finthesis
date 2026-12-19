# Research Note — Continual Learning and Adaptive Expert Systems

Status: Future research
Subsystems: Forge Lab, Spectra, Inference
Priority: After initial feature engineering and backtesting infrastructure

## Objective

Investigate whether incremental learning, adaptive expert selection and historical knowledge retention outperform conventional rolling retraining under nonstationary financial distributions.

## Reference projects

### River

https://github.com/online-ml/river

Candidate dependency for online machine learning and concept drift detection.

Investigate:

- Incremental classification and regression.
- Adaptive Random Forests.
- Hoeffding Adaptive Trees.
- ADWIN and Page-Hinkley drift detection.
- Progressive evaluation with delayed labels.
- Incremental preprocessing and normalization.
- Model serialization and recovery.

### Prizma

https://github.com/nazmiefearmutcu/Prizma

Experimental reference for continual learning through surprise-gated predictive-coding experts.

Investigate:

- Reconstruction-error-based expert routing.
- Automatic expert recruitment.
- Expert consolidation and knowledge retention.
- Reactivation of previously learned environments.
- Catastrophic forgetting prevention.
- Bounded expert populations and retirement policies.
- Local learning without conventional backpropagation.

Prizma reports strong retention on distinguishable synthetic domains but underperforms conventional neural networks in an ambiguous-domain control. Financial applicability remains unvalidated.

## Research hypotheses

- Financial environments exhibit recurring, statistically distinguishable structures.
- Previously trained models retain predictive information when similar environments recur.
- Selective expert reactivation improves adaptation speed relative to retraining.
- Adaptive learning reduces catastrophic forgetting without excessive computational overhead.
- Combining reconstruction-based routing with predictive performance monitoring improves robustness to conditional concept drift.

## Critical distinction

Distinguish between changes in the marginal feature distribution:

    P_t(X) != P_{t+1}(X)

And changes in the conditional predictive relationship:

    P_t(Y|X) != P_{t+1}(Y|X)

Reconstruction-based routing may recognize familiar observations while selecting a historically competent but currently obsolete expert.

Investigate complementary mechanisms using matured prediction residuals, calibration deterioration and supervised drift detection.

## Experimental comparison

Evaluate:

1. Static model trained once.
2. Expanding-window retraining.
3. Rolling-window retraining.
4. River incremental learning.
5. Drift-triggered model replacement.
6. Prizma-style adaptive expert recruitment.
7. Hybrid expert routing with predictive performance monitoring.
8. Oracle regime selection as a diagnostic upper bound where appropriate.

## Candidate Spectra features

- Realized volatility and higher-order moments.
- Order flow imbalance.
- VPIN and signed trade volume.
- Kyle's lambda and market impact.
- Order book liquidity and resiliency.
- Spread and depth dynamics.
- Funding rates and open interest.
- Cross-exchange basis.
- Return autocorrelation and persistence.
- Cross-asset correlation structure.

## Evaluation requirements

- Identical feature and label definitions across models.
- Strict chronological evaluation.
- Delayed-label availability respecting prediction horizons.
- Purging and embargoes where applicable.
- No retrospective regime information available during inference.
- Multiple instruments, exchanges and historical periods.
- Independent holdout datasets.
- Transaction costs, latency and execution assumptions.
- Reproducible experiments, including negative results.

## Evaluation metrics

- Out-of-sample predictive performance.
- Calibration and log loss.
- Adaptation latency following distribution changes.
- Catastrophic forgetting.
- Historical expert reactivation performance.
- Expert utilization, growth and redundancy.
- False-positive drift detection.
- Computational latency and memory consumption.
- Net economic performance and risk-adjusted returns.

## Architectural direction

Spectra produces canonical financial features. Forge Lab orchestrates experiments, validation and model comparison. Workshop inference components eventually provide historical and live prediction capabilities.

Keep financial feature computation independent of learning algorithms.

Support interchangeable model implementations with explicit contracts for prediction, incremental updates, delayed supervision, checkpointing and state restoration.

Initially leverage existing Python libraries for experimentation. Consider specialized Rust implementations only after establishing empirical value and identifying measurable performance requirements.

Do not introduce mandatory dependencies or modify the current implementation roadmap until the research phase begins.
