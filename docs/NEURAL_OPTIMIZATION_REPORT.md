# Neural optimization report

Reviewed: 2026-11-09.

**The requested 95% accuracy was not achieved on development and nested evaluation.**

The training-CV-selected configuration, **Adam Tanh 64→32, richer text, mild weights**, reached **66.54% development accuracy**. The complete model-selection procedure reached **65.51% grouped nested-CV accuracy**. These are full-population, exact five-class expert-KTAS scores. Independent 95% accuracy remains unestablished.

## What was tested

Nine configurations were declared before this run. They compare full-batch L-BFGS against Adam, stronger L2 regularization, reduced class-weight strength, a larger complaint-text representation, and equal probability means across three fixed seeds. L-BFGS is a reasonable experiment for a small dataset; its suitability here must be determined empirically. See [scikit-learn neural models](https://scikit-learn.org/1.8/modules/neural_networks_supervised.html) and the [MLPClassifier API](https://scikit-learn.org/1.8/modules/generated/sklearn.neural_network.MLPClassifier.html).

- Adam uses an inner early-stopping split, with identical intake signatures kept apart when grouped stopping is enabled. Preprocessing is fitted on inner training rows before epoch selection, then refitted on the complete outer training set for the selected epoch count.
- L-BFGS fits a regularized full-batch neural network on the available training rows. It does not call incremental `partial_fit`; any convergence warnings and iteration limits are recorded.
- Loss weights use training-set class counts, normalized to mean row weight one and capped at four. Milder weighting uses an inverse-frequency power of 0.25, compared with 0.5 in the control. Loss weighting and resampling are mutually exclusive.
- The richer-text trial increases the character-ngram vocabulary limit from 512 to 2,048 and SVD components from 64 to 128. Vocabulary, projection, imputation and scaling remain training-fitted.
- Each ensemble includes all seeds 42, 73 and 101 with equal probability weight, after aligning class columns. No seed is chosen using development predictions. Averaging is not calibration.

The intake fields and native expert-KTAS labels are preserved. Hospital/site, source identifiers, outcomes and other datasets' triage scales are excluded as predictors. Existing target-free clinical signals and independent workflow guardrails use selected criteria from the [WHO/ICRC/MSF IITT tool](https://www.who.int/tools/triage); this project does not implement the complete IITT or map its categories to learned KTAS labels.

## Complete development comparison

Training: 1,011 rows; development: 254 rows; 2 overlapping training signatures purged. All development cases are included. Urgent recall means detecting native KTAS 1/2 together; undertriage means predicting a numerically larger, less urgent level than the expert label.

| Configuration | Train accuracy | Development accuracy | Macro-F1 | Urgent recall | Undertriage |
|---|---:|---:|---:|---:|---:|
| Previous Tanh 128→64 + grouped stopping | 77.55% | 68.90% | 0.6337 | 77.55% | 13.78% |
| Adam Tanh 64→32, unweighted, L2 | 74.09% | 67.72% | 0.5490 | 69.39% | 12.99% |
| Adam Tanh 64→32, richer text, mild weights **(CV selected)** | 83.18% | 66.54% | 0.5936 | 69.39% | 14.57% |
| Adam ReLU 128→64, mild weights, L2 | 83.38% | 69.69% | 0.5885 | 67.35% | 14.17% |
| L-BFGS Tanh 32 | 100.00% | 68.11% | 0.6165 | 63.27% | 14.57% |
| L-BFGS Tanh 64, stronger L2 | 94.56% | 70.08% | 0.6183 | 75.51% | 12.60% |
| L-BFGS ReLU 32→16 | 100.00% | 62.20% | 0.5213 | 65.31% | 18.90% |
| Adam three-seed probability mean | 77.84% | 68.11% | 0.6256 | 77.55% | 12.99% |
| L-BFGS three-seed probability mean | 100.00% | 68.50% | 0.5987 | 69.39% | 13.78% |

![Full-population neural accuracy comparison](figures/neural_optimization.png)

The highest observed development accuracy was 70.08% for L-BFGS Tanh 64, stronger L2. This is a descriptive maximum across trials, not an independent model-selection result.

### Why the selected model may differ from the accuracy leader

The retained selection objective is **0.4 macro-F1 + 0.3 exact accuracy + 0.3 urgent recall**. Each candidate is evaluated on three group-disjoint training folds. Development labels do not choose the winner. Accuracy is reported alongside the composite so a gain obtained by neglecting rare or urgent classes remains visible.

| Training-CV comparison | Configuration | CV accuracy | CV macro-F1 | CV urgent recall | Composite |
|---|---|---:|---:|---:|---:|
| Composite selected | Adam Tanh 64→32, richer text, mild weights | 65.68% | 0.5944 | 65.48% | 0.6312 |
| Accuracy leader | Adam Tanh 64→32, richer text, mild weights | 65.68% | 0.5944 | 65.48% | 0.6312 |

In this run, the composite winner was also the training-CV accuracy leader. The maximum development score did not determine which model was selected.

A 100% training score describes fitting the observations used to optimize the network. It does not establish 95% accuracy on future patients; a large training–validation gap indicates overfitting.

**Optimizer limitation:** 3 single-model L-BFGS trials reported nonconvergence at their fixed iteration budget. Their scores describe budget-limited runs, not fully converged optima; iteration counts and warning messages are retained in the results JSON.

## Grouped nested evaluation and hospital transfer

The complete candidate selection is repeated inside each of three outer grouped folds. The outer labels are excluded from that fold's fitting and model selection. Since these same source cases have been used in prior experiments, the comparison remains exploratory.

| Selection policy | Exact accuracy | Macro-F1 | Urgent recall | Undertriage |
|---|---:|---:|---:|---:|
| Previous larger-network policy | 65.51% | 0.5881 | 70.73% | 16.65% |
| Current nine-configuration policy | 65.51% | 0.6139 | 68.29% | 18.00% |

For hospital transfer, candidates are selected and trained using only the other hospital. Identical intake signatures shared with the target hospital are purged from source training. These results directly test a change of source hospital; they must accompany pooled scores.

| Evaluation | Exact accuracy | Macro-F1 | Urgent recall | Undertriage |
|---|---:|---:|---:|---:|
| Previous: held-out hospital 1 | 50.44% | 0.4210 | 51.16% | 19.19% |
| Previous: held-out hospital 2 | 38.86% | 0.2789 | 4.37% | 56.13% |
| Current: held-out hospital 1 | 50.44% | 0.4210 | 51.16% | 19.19% |
| Current: held-out hospital 2 | 54.92% | 0.4835 | 35.63% | 32.12% |

**Important transfer limitation:** hospital 2 urgent recall 35.63%. The model misses a substantial share of urgent cases under this site shift. A pooled accuracy gain does not justify deploying this research checkpoint.

## The 95% target and what the data supports

The source has **1,267 cases**, with class counts KTAS 1: 26, KTAS 2: 220, KTAS 3: 487, KTAS 4: 459, KTAS 5: 75. There are no new patients or independently reviewed labels in this optimization.

At least 95% on 254 development cases requires **242 correct predictions** and at most 12 errors. The selected model achieved **169/254 correct**. Across grouped outer predictions it achieved **830/1267 correct**, against 1204 required for a 95% point score.

All existing development/outer splits have been examined in prior research, and the public release lacks stable patient identifiers. Signature grouping prevents identical inputs crossing folds but cannot establish patient independence. Hospital-specific missingness remains substantial: in the earlier source audit SpO₂ was absent in all hospital-1 records and in about 1.55% of hospital-2 records.

No labels were changed, no easy-only or confidence-filtered subset was substituted, and no synthetic test cases were introduced. Meeting a 95% training score or reporting accuracy on a filtered subset would not satisfy the requested full-population predictive target. These experiments do not prove 95% is impossible; they do show that the current evidence does not support it. Additional representative clinician-labelled intake data, missing-feature review and an untouched prospective test cohort are the next evidence-building steps.

## Files, artifacts and verification

- `backend/ml/training/optimized_neural.py`: full-batch L-BFGS model, strict intake schema and class-aligned fixed-seed probability ensemble.
- `backend/ml/training/accuracy_optimization.py`: nine fixed candidates, grouped training selection, complete development results, nested evaluation and source-only hospital tests.
- `backend/ml/training/neural_network.py` and `backend/ml/preprocessing/pipeline.py`: optional grouped inner stopping and configurable complaint vocabulary; legacy defaults retained.
- `backend/tests/test_optimized_neural.py`: schema, fit isolation, convergence, weighting, seed, probability alignment and serialization checks.
- `docs/NEURAL_OPTIMIZATION_RESULTS.json`: measured metrics and complete trial specifications.
- `output/datasets/ktas_accuracy_optimization/selected_neural_research.joblib`: selected research checkpoint; schema `ktas-optimization-research-v1`, model version `3.4.0-research`.

The runner records identical serving-artifact hashes before and after training and verifies matching predictions after reloading the research checkpoint. This reporter also checks the current serving files against the recorded final hashes.

| Preserved artifact | SHA-256 | Matches earlier verification |
|---|---|---|
| `triage_model.joblib` | `ea4762c8eceba50cb470a78e5d29ef52a87e96ad3f58ef8dadaed127d5db35a8` | Yes |
| `ktas_neural_network.joblib` | `e814a2d957fa5653ad73b10545b4fb3cb669d3a3febdcdfd5f8487d62f83c4df` | Yes |

Research-checkpoint SHA-256: `2b77da08e97a1a90216fc08df2874d44f4a744b0284d9ef30d6deee6e6998b89`.

Measured runtime: Python 3.14.0, scikit-learn 1.8.0. Weighted neural fitting requires scikit-learn ≥1.7. The backend dependency contract still pins scikit-learn 1.6.1; do not load these 1.8.0 research artifacts into that runtime. Retrain and serve with a matching reviewed dependency contract. The existing serving files are preserved; no research checkpoint was promoted or backend service restarted by this experiment.

For an isolated Python >=3.11 research environment, install `backend/ml/training/requirements-optimization.txt`; serving dependencies remain separate.

From `backend`, reproduce the measurements/report with:

```powershell
python -m ml.training.accuracy_optimization
python -m ml.evaluation.report_optimization
python -m pytest -q -p no:cacheprovider tests/test_optimized_neural.py tests/test_neural_network.py tests/test_weighted_neural.py tests/test_nhamcs.py
```

Verification status: the artifact round-trip and preservation checks are recorded in the results JSON. Measured checks are recorded in `docs/NEURAL_OPTIMIZATION_VERIFICATION.json`: **192 backend tests passed**, including the 42 focused neural tests; **23 shared offline boundary cases and two escalation regressions passed**. Fresh-process inference on both preserved legacy artifacts produced finite five-class probabilities summing to one. The backend run emitted existing test JWT-key-length and HTTP-422 deprecation warnings.

## Separate NHAMCS larger-network context

In the previous native NHAMCS follow-up, the validation-selected larger network reached **56.41%** on the 2022 evaluation year, versus **50.71%** for its small neural control. Its immediate/emergent recall was 49.23%. NHAMCS IMMEDR is its own label scale, not expert KTAS or ESI; these percentages measure a different task and must not be pooled or presented as current KTAS accuracy. The 2022 records were previously inspected, so that follow-up is exploratory as well.
