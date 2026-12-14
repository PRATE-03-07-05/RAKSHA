# Lampang ESI training and optimization report

Completed 11 November 2026.

**The 95% exact-accuracy target was not reached.** The validation-selected policy achieved **80.51%** on **8,495 held-out encounters**: 6,839 correct. Its descriptive encounter-level 95% Wilson interval is 79.65%–81.33%.

The strongest validation-selected neural network achieved **79.00%** on the same test. The shared-input model achieved **70.04%**. These are native routine-ESI results, not expert-KTAS or Indian community-referral accuracy. No serving model was replaced.

![Held-out exact accuracy](figures/lampang_accuracy.png)

## Data and preprocessing

Source: [Noppadon Seesuwan's original Lampang release](https://doi.org/10.6084/m9.figshare.26232080.v1), CC BY 4.0. Attribution is retained in the importer/provenance. The 45,245-row source workbook is preserved unchanged; 42,474 records aged 16+ form the research cohort.

The [primary preprint](https://www.preprints.org/manuscript/202408.0428/v1) describes routine nurse ESI and complete-case selection. Its 2023–2024 methods dates conflict with the repository's 2026–2027 description; no encounter dates are released to resolve this. GCS, coded complaints and routine labels retain their original meanings.

- All eligible adult rows were retained. Four adult records had systolic BP below diastolic; both readings became missing, with their rows retained. Two zero pulse readings were preserved because their meaning is unresolved.
- Missing numeric values are handled using training-only imputation for linear/forest/neural models, or native missing-value handling for boosters. Scaling and one-hot vocabularies fit on training data only.
- Seven target-free derived values were added: pulse pressure, calculated MAP, shock index, respiratory/pulse ratio, oxygen deficit, zero-pulse flag and missing-BP flag. No rule generated or overwrote an ESI label.
- `ett`, `tt`, raw `map`, row index and the target were excluded as predictors. Index is retained only as an encounter key; unclear procedure fields were never used.

## Frozen evaluation design

| Partition | Encounters | Purpose |
|---|---:|---|
| Train | 25,484 | Fit candidate parameters and preprocessing |
| Validation | 8,495 | Early stopping, model/ensemble selection and calibration |
| Test | 8,495 | Final evaluation after selection was frozen |

The split uses stratified grouping on the eight shared inputs. Exact duplicate intake records stay in one partition, including the one duplicate pair. All 8,495 eligible test records are scored; there is no confidence filtering, easy-case selection, synthetic test data or ESI-to-KTAS mapping.

Patient IDs, encounter dates and independent sites are unavailable. Grouping identical inputs does not establish patient independence. The test was unused for fitting or choosing a model, but remains a random internal evaluation of a selected single-hospital cohort. Confidence intervals do not adjust for unknown repeated patients.

## Methods tried

**27 base configurations**: logistic regression, Extra Trees, Random Forest, nine XGBoost depth/feature combinations plus one weighted booster, six LightGBM configurations, and eight neural networks.

Three input sets were compared: (1) eight shared measurements; (2) those measurements plus GCS, sex and complaint category; (3) the clinical set plus carrier, transport and shift. Improvements from extra fields cannot be transferred to the current application by inventing those observations.

Networks used ReLU, tanh and sigmoid activations; Adam and momentum/Nesterov SGD; architectures up to 512→256→128 hidden units; He initialization for ReLU and Glorot for other layers; L2 regularization; minibatches; and validation early stopping. Moderate capped class-loss weighting was tested without oversampling. No synthetic patient records were added.

Boosters varied depth or leaf count, used shrinkage, regularization, row/column subsampling and validation early stopping. Probability ensembles compared top tree models and neural/tree combinations. Bounded class-probability offsets were tuned on validation only. Temperature calibration was also fitted on validation; a positive temperature preserves the winning class.

Selection maximized validation exact accuracy, with macro-F1 and high-acuity recall as tie-breakers. Final policies and epoch/tree counts were saved before reading the final test partition. Their constituent models were refitted on all 33,979 development records using frozen counts.

**Selected policy:** `three_trees_neural_offsets`. Members: `xgb_workflow_d6`, `xgb_workflow_d4`, `xgb_workflow_d8`, `nn_large_relu`. Weights: `[0.3, 0.3, 0.3, 0.1]`. Class multipliers: `[1.0, 1.0, 1.0, 1.4918246976412703, 0.6703200460356393]`. Temperature: `0.9577`.

## Final held-out results

| Frozen comparison | Exact accuracy | Macro-F1 | High-acuity recall | Within one level |
|---|---:|---:|---:|---:|
| Selected policy | 80.51% | 0.5918 | 92.28% | 99.35% |
| nn_large_relu | 79.00% | 0.5936 | 90.63% | 98.91% |
| xgb_core_d4 | 70.04% | 0.4692 | 85.78% | 96.09% |
| Majority baseline | 55.42% | 0.1426 | 100.00% | 90.48% |

Within-one-level accuracy is a different, less strict metric and does not satisfy a 95% exact-class target. The majority baseline always chooses ESI 2; its high-acuity recall therefore does not establish useful five-class discrimination.

Selected-policy high-acuity misses: **436/5,646** recorded ESI 1/2 cases were predicted as 3–5. Undertriage across all five levels: **11.01%**. Overtriage: **8.49%**.

**Material weakness: ESI 5 recall is 0.00%.** Exact-accuracy selection favors the common classes and the selected policy does not adequately recover this rare class. The aggregate accuracy and high within-one-level score must not conceal this failure. Class weighting was compared on validation, but did not win the stated exact-accuracy objective. This is a research artifact, not a validated clinical replacement.

| Recorded ESI | Test support | Precision | Recall | F1 |
|---|---:|---:|---:|---:|
| 1 | 938 | 91.74% | 76.97% | 0.8371 |
| 2 | 4,708 | 90.63% | 89.55% | 0.9009 |
| 3 | 2,040 | 69.17% | 74.80% | 0.7188 |
| 4 | 643 | 44.12% | 58.32% | 0.5023 |
| 5 | 166 | 0.00% | 0.00% | 0.0000 |

![Selected model confusion matrix](figures/lampang_confusion.png)

Calibrated test log loss: `0.4722`; multiclass Brier score: `0.2667`; 10-bin expected calibration error: `0.0117`. Uncalibrated test log loss was `0.4723`. Validation-fitted calibration is not a guarantee of calibration on a new hospital.

## All candidate validation results

The following values were used for selection and are not final-test accuracies. The highest score after searching many candidates can be optimistic; the separate test above is the primary result.

| Configuration | Inputs | Validation accuracy | Macro-F1 | Selected epochs/trees |
|---|---|---:|---:|---:|
| `xgb_workflow_d6` | workflow | 80.98% | 0.6318 | 413 |
| `xgb_workflow_d4` | workflow | 80.98% | 0.6292 | 674 |
| `xgb_workflow_d8` | workflow | 80.82% | 0.6365 | 296 |
| `xgb_workflow_weighted` | workflow | 80.35% | 0.6509 | 563 |
| `random_forest_workflow` | workflow | 80.04% | 0.5936 | N/A |
| `lgb_workflow_l31` | workflow | 79.75% | 0.6220 | 248 |
| `lgb_workflow_l63` | workflow | 79.38% | 0.6201 | 170 |
| `nn_large_relu` | workflow | 79.18% | 0.5904 | 26 |
| `nn_weighted_relu` | workflow | 78.74% | 0.6426 | 16 |
| `xgb_clinical_d7` | clinical | 78.34% | 0.5536 | 334 |
| `xgb_clinical_d3` | clinical | 78.30% | 0.5611 | 991 |
| `xgb_clinical_d5` | clinical | 78.20% | 0.5552 | 516 |
| `xgb_clinical_d9` | clinical | 78.10% | 0.5591 | 235 |
| `nn_tanh` | clinical | 77.14% | 0.5356 | 53 |
| `nn_momentum_relu` | clinical | 77.10% | 0.5239 | 65 |
| `nn_deep_relu` | clinical | 76.95% | 0.5144 | 16 |
| `extra_trees_clinical` | clinical | 76.93% | 0.5474 | N/A |
| `nn_small_relu` | clinical | 76.88% | 0.5426 | 67 |
| `nn_sigmoid` | clinical | 76.88% | 0.5161 | 219 |
| `lgb_clinical_l15` | clinical | 76.74% | 0.5471 | 326 |
| `lgb_clinical_l31` | clinical | 76.63% | 0.5456 | 252 |
| `lgb_clinical_l63` | clinical | 76.52% | 0.5447 | 141 |
| `xgb_core_d4` | core | 69.69% | 0.4720 | 381 |
| `xgb_core_d7` | core | 69.32% | 0.4688 | 209 |
| `lgb_core_l31` | core | 69.29% | 0.4802 | 168 |
| `linear_clinical` | clinical | 69.17% | 0.4574 | N/A |
| `nn_core_relu` | core | 68.35% | 0.4648 | 70 |

![Neural-network validation curves](figures/lampang_neural_learning.png)

## Interpretation and next work

The selected policy needed 8,071 correct test decisions to reach 95%; it produced 6,839. Further increases in model size or repeated tuning on this test would not establish a valid 95% result. This run does not prove that 95% is mathematically impossible; it records what the reviewed methods achieved.

The most useful next evidence is more complete initial clinical context, clearer field timing/semantics, independently reviewed urgency labels, and patient/site/time identifiers. An independent cohort is required before claiming clinical generalization. Preserve this test's inspection history in subsequent experiments.

## Verification

The 31 focused regression tests passed, including the new Lampang tests, existing dataset-source isolation tests and weighted-neural tests. LightGBM emitted one non-fatal feature-name warning. Saved test predictions, all reported metric calculations, partition hashes and exact checkpoint reload were independently rechecked. The three plots were visually inspected.

## Files and reproduction

- Importer: `backend/ml/data/prepare_lampang.py`.
- Models and research prediction: `backend/ml/training/lampang_models.py`.
- Frozen benchmark: `backend/ml/training/lampang_benchmark.py`.
- Regression tests: `backend/tests/test_lampang.py`.
- Optional research versions: `backend/ml/training/requirements-lampang.txt`.
- Source/partitions: `output/datasets/lampang_triage_2024/` and `output/datasets/lampang_native_v1/`.
- Models, protocol, selection, predictions and full results: `output/datasets/lampang_models_v1/`.
- Selected artifact: `output/datasets/lampang_models_v1/selected_esi_research.joblib`.
- Compact audit files: `docs/LAMPANG_IMPORT_PROFILE.json`, `docs/LAMPANG_BENCHMARK_RESULTS.json` and `docs/LAMPANG_VERIFICATION.json`.

Run from `backend` in an environment containing the pinned optional research dependencies:

```powershell
python -m ml.data.prepare_lampang --output ../output/datasets/lampang_native_NEW
python -m ml.training.lampang_benchmark --input-dir ../output/datasets/lampang_native_NEW --output-dir ../output/datasets/lampang_models_NEW --package-dir ../output/dataset_readers --jobs 3
python -m ml.evaluation.report_lampang --results ../output/datasets/lampang_models_NEW/results.json
```

Use fresh directories; completed results and source partitions are protected from accidental overwrite. Re-running this split does not make its already-inspected test independent again.

Only load locally produced trusted joblib artifacts. This artifact is explicitly marked research-only/native ESI and is incompatible with the existing KTAS serving schema. Its reloaded predictions matched exactly. Canonical model/data hashes and tests are recorded in the verification file; the web application and clinical guardrails were not changed.
