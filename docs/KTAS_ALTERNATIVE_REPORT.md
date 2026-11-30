# Different KTAS learning approaches

Completed 9 November 2026.

**Outcome:** four new learning families, eleven base configurations and fourteen fixed policies were trained and evaluated. The strongest observed development result was **72.05%**, from `spline_neural_mean`. The training-selected `hierarchical_original` scored **70.08%**. Complete nested selection scored **68.19%**. The 95% exact-accuracy goal remains unmet.

## What changed in the models

1. **Smooth additive models.** Cubic [spline bases](https://scikit-learn.org/stable/modules/generated/sklearn.preprocessing.SplineTransformer.html) allow each vital sign to have a nonlinear relationship with urgency. Five uniformly spaced knots per supported numeric field, constant extrapolation, categorical intake fields and learned complaint word/bigram/character features feed regularized multinomial logistic regression. Shock index and BP-derived arithmetic terms get separate four-knot bases. C=0.3 and C=3 compare stronger/weaker regularization. Training medians impute missing values inside each partition; variable missingness flags stay explicit.

2. **Case-based prediction.** A custom mixed distance compares each new case with training intake records. Observed numeric differences use training-only interquartile ranges and are capped at one; categorical mismatches use shared known fields. Unobserved pairs do not become normal values. Character-TF-IDF cosine distance adds complaint similarity when both complaints exist. A 0.1 overlap penalty discourages low-overlap matches. Seven or 21 neighbours contribute exponentially weighted votes (temperature 0.15), plus a small training-prior smoothing term. Text weights 0.60/0.85 are fixed candidates. This is custom case retrieval, not the missing-value-unsupported default sklearn KNN metric.

3. **Urgent-first hierarchy.** One logistic head estimates the probability of KTAS 1/2 versus 3/4/5; a second distinguishes 1 from 2; a third distinguishes 3, 4 and 5. The shared spline/text representation is fitted only on training inputs. Final probabilities multiply branch mass by within-branch probabilities and still predict one of the original five levels. A second candidate balances only the urgent/nonurgent gate. The gate does not redefine RAKSHA workflow risk or use a manually selected clinical threshold.

4. **Generative vital/text classification.** [Categorical Naive Bayes](https://scikit-learn.org/stable/modules/generated/sklearn.naive_bayes.CategoricalNB.html) models up to eight training-quantile bins per supported vital, a separate missing-value bin and categorical intake states. Multinomial Naive Bayes models learned complaint unigram/bigram counts. Their log probabilities combine with text weights 0.5 or 1.5; the text class prior is subtracted so it is counted once. Laplace smoothing is one. These independence assumptions differ from discriminative neural/tree models.

**Training-support masks:** spline and neighbour models ignore numeric fields that never vary in their training partition; spline missingness flags also require training variation. A newly present measurement at the held hospital therefore cannot activate an unlearned spline for a previously absent field. Bayes binning also skips unsupported numeric fields. This is a design safeguard; no separate ablation establishes how much it contributes to the measured scores.

The existing rich linear and grouped-stopping tanh neural models provide controls. Three additional policies use fixed probability means: spline/neighbours, spline/hierarchy/Bayes, and spline/neural. No test-derived weights or new model dependencies were added.

## Data and evaluation

Data remains the 1,267 original [Moon et al. expert-KTAS records](https://doi.org/10.1371/journal.pone.0216972), CC BY 4.0. Inputs remain the eleven reviewed intake fields; target is original `ktas_expert` 1-5. Outcomes, site IDs, source rows and other triage scales are excluded from prediction. No synthetic patients, label changes or selective exclusion of hard evaluated cases are used.

The reused development split has 254 rows; training has 1011 rows after purging 2 overlapping input signatures. Three grouped training folds select by exact accuracy, with macro-F1 and urgent recall breaking ties. That choice is recorded before development scoring. Complete model selection repeats in three outer grouped folds. Hospital checks select and fit using only the other hospital. Identical intake signatures stay together, but no stable patient IDs are available; this does not prove patient independence. All these source records/holdouts have been inspected before, so even nested results are exploratory reuse.

## Development results

| Approach | Accuracy | Macro-F1 | KTAS 1/2 recall | Less-urgent predictions |
|---|---:|---:|---:|---:|
| Spline + neural mean | 72.05% | 0.6542 | 73.47% | 11.42% |
| Spline + neighbours mean | 70.87% | 0.6501 | 67.35% | 12.99% |
| Urgent-first hierarchy (CV selected) | 70.08% | 0.5956 | 67.35% | 12.60% |
| Spline + hierarchy + Bayes mean | 69.29% | 0.5642 | 67.35% | 12.99% |
| Additive splines, C=0.3 | 69.29% | 0.5534 | 65.31% | 13.78% |
| Rich linear control | 68.90% | 0.6530 | 71.43% | 13.39% |
| Neural control | 68.90% | 0.6337 | 77.55% | 13.78% |
| Additive splines, C=3 | 68.11% | 0.5905 | 69.39% | 12.60% |
| Binned/text Bayes, text weight 0.5 | 67.32% | 0.5567 | 69.39% | 12.60% |
| Binned/text Bayes, text weight 1.5 | 66.93% | 0.6369 | 65.31% | 12.99% |
| Mixed neighbours, k=21, text=60% | 66.93% | 0.5163 | 59.18% | 14.96% |
| Mixed neighbours, k=7, text=60% | 66.54% | 0.5845 | 61.22% | 16.54% |
| Mixed neighbours, k=21, text=85% | 65.75% | 0.4768 | 57.14% | 16.54% |
| Balanced urgent-first hierarchy | 65.35% | 0.5703 | 77.55% | 10.24% |

The selected hierarchy got 178/254 correct; 95% would require at least 242/254. Its full-training accuracy was 81.01%. The highest development result is descriptive; it did not replace the training-only selection.

## Nested and hospital results

Complete nested selection got **864/1267 correct (68.19%)**, with macro-F1 0.6121, urgent recall 63.01% and less-urgent prediction rate 15.86%.

| Outer fold | Inner-selected policy | Accuracy | Urgent recall |
|---|---|---:|---:|
| 1 | Spline + hierarchy + Bayes mean | 65.40% | 62.20% |
| 2 | Spline + neighbours mean | 69.91% | 56.10% |
| 3 | Spline + neural mean | 69.27% | 70.73% |

| Held-out hospital | Source-only selected policy | Accuracy | Urgent recall | Less-urgent predictions |
|---|---|---:|---:|---:|
| 1 | Urgent-first hierarchy | 57.27% | 60.47% | 15.70% |
| 2 | Spline + neural mean | 50.78% | 23.75% | 40.07% |

The previous XGBoost/neural procedure scored 863/1267 (68.11%) on the same grouped outer evaluation. This round changes that total by **1 correct prediction(s)**. That small difference does not establish a meaningful accuracy gain. Nested urgent recall changed from 60.98% to 63.01%. The previous highest development accuracy, 73.62%, remains higher than this round's best. Repeated choices based on these results can overfit the research process itself.

![Alternative-method comparison](figures/ktas_alternatives.png)

## Practical conclusion

The new methods show tradeoffs rather than a route to 95%. Balancing the hierarchy's gate matches the neural control's development urgent recall but reduces exact accuracy; nearest-neighbour and Bayes configurations score lower; spline/neural averaging improves development accuracy over the neural control while reducing its urgent recall. Cross-hospital results remain too weak to justify promoting these models. No theoretical maximum accuracy is claimed. Current evidence does not demonstrate 95% performance, and further searches on the same records cannot establish independent patient performance. New expert-labelled intake records with complaint/context information and a locked patient/site test remain the most useful validation step.

All class scores are uncalibrated. The case-based checkpoints retain public training intake values and labels; keep them with the local research data. Only aggregate metrics/provenance are added to documentation. Source/derived rows, model files and per-record predictions remain in ignored output directories.

## Project changes and verification

- `backend/ml/training/alternative_models.py`: four new learning families, training-support handling, controls and fixed fusion definitions.
- `backend/ml/training/alternative_experiments.py`: fourteen-policy comparison, training-only selection, nested/hospital checks and saved models.
- `backend/ml/evaluation/report_alternatives.py`: reproducible aggregate report and figure.
- `backend/tests/test_alternative_models.py`: 16 checks for label exclusion, support masking, bounded splines, hierarchy probability mass, single-counted Bayes priors, train-only bins/vocabulary, deterministic retrieval and grouped selection.
- `output/datasets/ktas_alternatives/`: selected research checkpoint, all eleven fitted bases, all development policy probabilities, nested predictions, selection records and aggregate results.

Run from `backend/` using `ml/training/requirements-optimization.txt`; no CatBoost/XGBoost installation is needed for this experiment:

```powershell
python -u -B -m ml.training.alternative_experiments --jobs 3
python -B -m ml.evaluation.report_alternatives --results ../output/datasets/ktas_alternatives/results.json --docs-dir ../docs
python -B -m pytest -q -p no:cacheprovider tests/test_alternative_models.py
```

Use a fresh output directory for repeat runs. The selected artifact uses `ktas-alternatives-research-v1`, separate from the serving schema. The selected checkpoint reproduced all development probabilities after reload, and the runner verified both serving hashes were unchanged. No live intake field, API prediction model or workflow rule was changed. Full regression and independent artifact checks are recorded in `KTAS_ALTERNATIVE_VERIFICATION.json`.
