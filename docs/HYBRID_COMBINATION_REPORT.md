# Hybrid combination experiment report

Reviewed: 2026-11-09.

**The requested 95% accuracy was not achieved on development and nested evaluation.**

Training cross-validation selected **OOF learned weighted blend**. Its exact five-class expert-KTAS development accuracy is **71.26%**, with urgent KTAS 1/2 recall **69.39%**. The **entire policy-selection procedure** achieved **66.93%** in grouped nested evaluation. These are different evaluations: the development result belongs to the single policy chosen on the development-training set; nested accuracy pools predictions from policies chosen independently inside each outer training fold. Independent 95% performance remains unestablished.

## Techniques and combinations implemented

Six complementary experts feed eleven predeclared policies. The experiment preserves the original expert KTAS 1–5 target, the eleven reviewed intake fields and every evaluation case.

| Expert | What it adds |
|---|---|
| Standard neural network | Tanh 128→64 MLP, partial inverse-frequency loss weights, isolated grouped early stopping |
| Ordinal neural network | Four binary MLP heads learn P(KTAS > k), k=1…4, with distinct fixed seeds and training-only weights |
| Rich logistic regression | English word/bigram and character-ngram complaint TF-IDF plus numeric and context features |
| RBF SVM | Nonlinear kernel boundaries; normalized one-vs-rest decision margins are explicitly uncalibrated score surrogates |
| ExtraTrees | Randomized tree ensemble with 300 trees and minimum leaf size 3 |
| Vitals/context gradient boosting | Excludes SpO₂, complaint text and raw numeric missing flags to test a different dependence on hospital-specific inputs |

The ordinal heads' cumulative scores can cross. A per-row bounded, nonincreasing [isotonic projection](https://scikit-learn.org/1.8/modules/generated/sklearn.isotonic.isotonic_regression.html) reconciles them before differences produce five class probabilities. The projection operates on four predictions; it does not fit evaluation labels or assign KTAS labels from workflow rules.

Optional arithmetic inputs are HR/SBP, SBP−DBP and (SBP+2×DBP)/3. Missing measurements remain unknown, and zero/nonpositive systolic pressure cannot become a valid ratio. These arithmetic features do not implement a validated clinical risk score.

The vitals/context expert still receives derived clinical signals and their unknown-value indicators. Removing raw numeric missing flags does not make that expert independent of all missingness information or hospital-specific shortcuts.

The five combined policies are:

1. Equal probability mean of all six experts.
2. Equal mean of rich logistic regression, SVM and the standard neural network.
3. A nonnegative, sum-to-one blend learned from grouped training-only out-of-fold (OOF) predictions. It minimizes training OOF log loss plus a fixed 0.01 shrinkage penalty toward uniform weights using [SciPy SLSQP](https://docs.scipy.org/doc/scipy/reference/optimize.minimize-slsqp.html). Invalid optimization results fall back to uniform weights.
4. A logistic stacking model with C=0.3, trained on concatenated log scores from OOF experts.
5. A second fixed stacking model with C=3.

The combination designs follow the principles of [soft voting](https://scikit-learn.org/1.8/modules/generated/sklearn.ensemble.VotingClassifier.html) and [cross-validated stacking](https://scikit-learn.org/1.8/modules/generated/sklearn.ensemble.StackingClassifier.html). This project uses explicit grouped cross-fitting rather than the estimators' default random/internal folds. Voting, projection and stacking do not establish probability calibration, particularly for normalized SVM margins.

## Complete development results

Training has 1,011 cases and the reused development set has 254 cases; 2 training rows sharing an intake signature with development were purged. The table includes all eleven fixed policies. Urgent recall means detecting native KTAS 1/2 together. Undertriage means predicting a less urgent, numerically larger KTAS level than the expert label.

| Policy | Development accuracy | Macro-F1 | Urgent recall | Undertriage |
|---|---:|---:|---:|---:|
| Word + character logistic regression | 68.90% | 0.6530 | 71.43% | 13.39% |
| RBF support-vector machine | 70.47% | 0.6141 | 61.22% | 14.96% |
| ExtraTrees | 72.83% | 0.6257 | 57.14% | 14.96% |
| Vitals/context gradient boosting | 52.76% | 0.4198 | 36.73% | 23.23% |
| Standard neural network | 68.90% | 0.6337 | 77.55% | 13.78% |
| Ordinal neural network (four heads) | 69.69% | 0.5913 | 71.43% | 12.20% |
| Equal vote: all six experts | 72.05% | 0.6071 | 71.43% | 12.20% |
| Equal vote: text + SVM + neural | 70.08% | 0.6109 | 71.43% | 13.39% |
| OOF learned weighted blend **(CV selected)** | 71.26% | 0.6022 | 69.39% | 12.99% |
| OOF stacking, C=0.3 | 69.69% | 0.6364 | 75.51% | 12.20% |
| OOF stacking, C=3 | 68.90% | 0.5895 | 75.51% | 11.42% |

![All-case development accuracy and urgent recall](figures/hybrid_combination.png)

The maximum development accuracy among these policies is 72.83% for ExtraTrees. It is a descriptive maximum, not a reason to reselect a policy after examining development labels.

### Training-CV selection

The retained objective is **0.4 macro-F1 + 0.3 exact accuracy + 0.3 urgent recall**. The same held-out training folds are used for every policy, including the neural control.

| Comparison | Policy | CV accuracy | CV macro-F1 | CV urgent recall | Composite |
|---|---|---:|---:|---:|---:|
| Selected composite | OOF learned weighted blend | 69.24% | 0.5856 | 64.47% | 0.6354 |
| Accuracy leader | OOF learned weighted blend | 69.24% | 0.5856 | 64.47% | 0.6354 |
| Neural control | Standard neural network | 64.09% | 0.5921 | 67.01% | 0.6301 |

The selected policy changes same-fold CV accuracy by +5.15 percentage points relative to the neural control. This is a training-selection comparison, not an untouched test result. The composite winner and training-CV accuracy leader are the same policy.

## Three levels of leakage control

1. **Outer evaluation: 3 grouped folds.** Each outer holdout is excluded from expert fitting, fusion fitting and policy selection for that fold.
2. **Policy selection: 3 grouped folds inside each outer training set.** Held-out selection-fold labels score complete candidate policies; they do not fit that fold's blend weights or stacking coefficients.
3. **Expert OOF generation: 3 grouped folds inside each policy-selection training subset.** Each row's meta-training scores come from experts that did not train on its group. Blend weights and stackers are fitted only on these source OOF scores and source labels. Experts are then refitted on that source subset to predict the policy-selection holdout.

After a policy is chosen, expert OOF generation and fusion fitting are repeated using only the available outer source data. Hospital-transfer runs repeat the same process using only the other hospital. Recorded overlap counts are zero, and each OOF row is predicted exactly once. All learned preprocessing stays within its training context. Grouping identical full intake signatures is a partial safeguard; stable patient identifiers are unavailable.

## Nested evaluation and hospital transfer

| Selection procedure | Exact accuracy | Macro-F1 | Urgent recall | Undertriage |
|---|---:|---:|---:|---:|
| Previous nine-configuration neural selection | 65.51% | 0.6139 | 68.29% | 18.00% |
| Current eleven-policy hybrid selection | 66.93% | 0.6064 | 61.38% | 18.55% |

The current row measures the full selection procedure, allowing a different chosen policy in each outer fold. It is not simply the initial development-selected policy evaluated once on all rows. JSON also retains each fixed policy's outer scores for descriptive inspection.

Keeping the initial OOF learned weighted blend policy fixed gives a descriptive outer accuracy of 69.85% and urgent recall of 57.72%. That result does not replace the full selection audit above or justify choosing a policy after inspecting outer outcomes.

| Held-out hospital | Source-selected policy | Accuracy | Macro-F1 | Urgent recall | Undertriage |
|---|---|---:|---:|---:|---:|
| 1 | Ordinal neural network (four heads) | 47.24% | 0.4058 | **37.21%** | 37.79% |
| 2 | Standard neural network | 31.61% | 0.2078 | **3.12%** | 64.94% |

**Hospital-shift failure remains: hospital 1: urgent recall 37.21%; hospital 2: urgent recall 3.12%.** These source-selected models miss more than half of urgent cases under that shift. Better pooled accuracy does not establish adequate deployment performance.

### Learned blend weights

These weights are fitted on source-training OOF predictions for the development comparison. Each outer/site run refits its own weights. They are combination parameters, not causal feature importance or individual patient explanations.

| Expert | Global source-OOF weight |
|---|---:|
| Word + character logistic regression | 31.42% |
| RBF support-vector machine | 0.00% |
| ExtraTrees | 35.45% |
| Vitals/context gradient boosting | 9.53% |
| Standard neural network | 9.00% |
| Ordinal neural network (four heads) | 14.60% |

SLSQP success: **True**; uniform fallback used: **False**. Zero or small neural weights, if observed, mean the trained combination relied more heavily on other experts; they do not demonstrate a standalone neural gain.

## What the 95% target requires

The original dataset contains **1,267 expert-labelled KTAS cases**. Class counts are KTAS 1: 26, KTAS 2: 220, KTAS 3: 487, KTAS 4: 459, KTAS 5: 75. Rare-class performance therefore rests on small samples. There are no new patients or independently reviewed labels in this run.

On the 254 development cases, at least 95% requires **242 correct predictions** and at most 12 errors. The selected policy achieved **181/254 correct**. The outer selection procedure achieved **848/1267 correct**, against 1204 required for a 95% point score.

All source cases and existing holdouts have been inspected in earlier work. Even fully nested scoring here remains exploratory evidence on that reused source population. It cannot establish independent patient-level or prospective Indian community-care performance. No original labels were changed, no alternative triage scales were merged, and no confidence-filtered or synthetic test set was substituted. More representative clinician-labelled intake data, source-missingness review and an untouched prospective test cohort are needed before making a 95% deployment claim.

## Files, artifacts and reproduction

- `backend/ml/training/hybrid_models.py`: strict intake experts, richer text and arithmetic features.
- `backend/ml/training/ordinal_neural.py`: four threshold heads and label-free monotone projection.
- `backend/ml/training/hybrid_fusion.py`: grouped OOF generation, learned blend, stacking and frozen predictor.
- `backend/ml/training/hybrid_experiments.py`: fixed policies, three-level selection audit, development and hospital tests.
- `docs/HYBRID_COMBINATION_RESULTS.json`: complete measured specifications, scores, folds and fitting diagnostics.
- `output/datasets/ktas_hybrid_combinations/selected_hybrid_research.joblib`: version `3.5.0-research`, separate schema `ktas-hybrid-research-v1`; not promoted to serving.

The runner verifies matching predictions after checkpoint reload and identical active-model hashes before and after training. The reporter rechecks current serving files against those recorded hashes.

| Preserved artifact | SHA-256 |
|---|---|
| `triage_model.joblib` | `ea4762c8eceba50cb470a78e5d29ef52a87e96ad3f58ef8dadaed127d5db35a8` |
| `ktas_neural_network.joblib` | `e814a2d957fa5653ad73b10545b4fb3cb669d3a3febdcdfd5f8487d62f83c4df` |

Research checkpoint SHA-256: `468a13ad0671a78587dc3f1217f6afdf9bf04915527f8224a273c87ab32c5fc5`.

Measured runtime: Python 3.14.0, scikit-learn 1.8.0. No new training dependency was installed and the backend requirement pins remain unchanged. Weighted neural fitting requires scikit-learn ≥1.7; the backend currently pins 1.6.1, so these measured research artifacts require matching reviewed training/serving versions and must not be copied directly into that older runtime. Workflow escalation rules remain independent of the five-level model output.

From `backend`:

```powershell
python -m ml.training.hybrid_experiments
python -m ml.evaluation.report_hybrid
```

Verification: model round-trip and artifact preservation are recorded in the results JSON.

The recorded full backend suite passed **241 tests**, including **49 new hybrid/ordinal tests**, in 44.12 seconds. It reported 138 warnings: Existing test JWT key-length and deprecated HTTP-422 warnings. Exact outcomes are retained in `docs/HYBRID_COMBINATION_VERIFICATION.json`.

```powershell
python -u -B -m pytest -q -p no:cacheprovider tests
```

Optimization caveat: `output/hybrid_combinations.log` contains convergence warnings from some logistic fits reaching their iteration budget. Their measured predictions remain included; this report does not claim that every expert/stacking fit converged.
