# Another dataset and completed accuracy comparison

Completed 4 November 2026. I downloaded official CDC/NCHS NHAMCS emergency-department public-use files for 2019–2022 and trained **seven models**, including two neural networks. On the later-year 2022 test, the highest observed exact accuracy is **60.16% for logistic regression**. The highest neural accuracy is **50.71% for ReLU + Adam**. These are predictions of native NHAMCS immediacy, rather than KTAS; they do not establish an improvement to RAKSHA's current model.

## Dataset and independent test period

Source: [CDC NHAMCS data and documentation](https://www.cdc.gov/nchs/nhamcs/documentation/index.html), [official 2022 codebook](https://ftp.cdc.gov/pub/Health_Statistics/NCHS/Dataset_Documentation/NHAMCS/doc22-ed-508.pdf). Original SAS archives and derived records remain under ignored `output/datasets/nhamcs_2019_2022/`; their URLs and hashes are in [NHAMCS_IMPORT_PROFILE.json](NHAMCS_IMPORT_PROFILE.json).

The four releases contain **66,573 raw visit records**. After restricting to ages 16–120, observed/reported age and recorded native levels 1–5, **36,031 records** remain. Unknown, blank and no-triage responses are excluded; no target is imputed. Ages based on NCHS-imputed birth dates are excluded. Published age topcoding remains as released.

| Year | Retained records | Role |
|---|---:|---|
| 2019 | 10,591 | Initial training |
| 2020 | 8,090 | Initial training |
| 2021 | 8,939 | Model selection |
| 2022 | 8,411 | Held-out test |

Every fixed candidate is initially fit on **18,681 records from 2019–2020**. The model choice is saved using 2021 scores before any 2022 test prediction. All candidates are then refit on the same **27,620 records from 2019–2021**, with their original settings, and tested once on 2022. Test results for all candidates are shown descriptively; the selected candidate is not changed to the test winner.

The 2022 test includes 147 masked hospital codes and no exact intake-signature matches to the past-year training data. Native class counts are 1=130, 2=1,434, 3=4,612, 4=2,014, 5=221. Public hospital codes may be split/masked and are not established stable across years; the record code identifies a visit record, not a persistent patient. Therefore this is a later-year test, without a claim of patient- or hospital-independent validation.

## Inputs and target

The source target is **nhamcs_immediacy**, retaining IMMEDR: 1 Immediate, 2 Emergent, 3 Urgent, 4 Semi-urgent, 5 Nonurgent. It is neither expert KTAS nor a documented direct ESI equivalent.

Eleven source inputs are used: age, initial SpO2, RR, temperature, HR, systolic BP, diastolic BP, pain score and the first three coded patient reasons for visiting. The RFV codes are categorical symbols; no English complaint or clinical observation is invented. Numeric medians/scaling and reason-code encoding learn from the applicable training partition only. Reason encoding groups rare entries with a maximum of 64 categories per column.

NHAMCS `TEMPF` retains an implied decimal: **981 means 98.1°F**, then converts to Celsius. Negative missing codes and special Doppler code 998 become missing. Zero values documented in source reported ranges remain zero. Injury summary fields are excluded because CDC derives them partly from diagnoses. Final vital signs, diagnoses, procedures, tests, treatment, waiting time, disposition, admission and survey/hospital metadata are excluded from predictors.

## All seven models on 2022

| Model | Exact accuracy | Macro-F1 | Balanced accuracy | Immediate/emergent recall | Predicted less urgent than recorded |
|---|---:|---:|---:|---:|---:|
| Logistic regression | **60.16%** | 0.3149 | 30.27% | 20.59% | 21.07% |
| Gradient boosting | 59.84% | 0.3312 | 31.06% | 23.59% | **19.77%** |
| Neural ReLU + Adam | 50.71% | **0.3587** | 41.48% | 53.84% | 25.48% |
| Neural tanh + Adam | 47.19% | 0.3390 | 42.04% | 54.86% | 24.03% |
| Balanced gradient boosting — selected on 2021 | 43.57% | 0.3338 | 43.64% | 65.35% | 29.21% |
| Balanced random forest | 42.43% | 0.3328 | 44.00% | 62.92% | 32.02% |
| Balanced logistic regression | 40.02% | 0.3181 | **45.47%** | **66.69%** | 30.33% |

Predicting the most common past-year class, level 3, for every test case scores **54.83% accuracy**. Both neural networks fall below that baseline on exact accuracy, although they detect more immediate/emergent cases than the highest-accuracy models. The latter models' high-acuity recall is only 20.59–23.59%. Exact level-1 recall is **3.85% for ordinary logistic regression**, versus **30.77% for ReLU/Adam**; overall accuracy hides this weakness.

![NHAMCS test accuracy and selected-model errors](figures/nhamcs_benchmark.png)

The research selection rule is the existing fixed composite: **0.4 macro-F1 + 0.3 exact accuracy + 0.3 immediate/emergent recall**. It selects balanced gradient boosting on 2021. Ordinary gradient boosting has the highest 2021 exact accuracy, 59.35%, but a lower composite score. The different ranking is an explicit accuracy/recall trade-off, rather than a test-driven change of model.

## Neural network implementation

Both networks use **207 transformed inputs → 32 → 16 → 5 softmax outputs**, with Adam at learning rate 0.001, L2 alpha 0.1, batches of 128 and partial training-only class resampling. Max epochs are 150, with patience 15. The final ReLU refit uses **13 epochs**; tanh uses **25**. Median imputation, scaling and reason vocabulary fit only on the internal training portion before epoch selection; fresh transformations and weights are then refit on all available past-year records. Future-year labels and values do not enter these learned transformations.

The classical configurations are fixed before running: logistic regression C=1 with original/balanced weights; random forest with 250 trees, depth 16, leaf minimum 5 and balanced subsample weights; histogram gradient boosting with 150 iterations, 15 leaf nodes and L2 0.1 with original/balanced weights. There is no search expanded after reading 2022 performance.

## Selected-model details

Balanced gradient boosting, chosen before testing, has test accuracy **43.57%**, macro-F1 **0.3338**, balanced accuracy **43.64%**, high-acuity ROC-AUC **0.7849** and high-acuity average precision **0.4817**. Probabilities are uncalibrated. Its 29.21% less-urgent prediction rate measures disagreement with the recorded category, rather than a validated clinical outcome.

| Recorded native level | Test records | Precision | Exact-level recall | F1 |
|---|---:|---:|---:|---:|
| 1 Immediate | 130 | 5.57% | 33.85% | 0.0957 |
| 2 Emergent | 1,434 | 38.12% | 51.60% | 0.4385 |
| 3 Urgent | 4,612 | 75.18% | 37.97% | 0.5045 |
| 4 Semi-urgent | 2,014 | 44.90% | 51.34% | 0.4790 |
| 5 Nonurgent | 221 | 9.16% | 43.44% | 0.1513 |

Descriptive hospital-code bootstrap 95% intervals are **42.02–45.16% for accuracy** and **62.72–67.91% for immediate/emergent recall**. These resample masked hospital codes and are not full NHAMCS design-based national intervals. Primary scores concern unweighted observed visits. A secondary PATWT-weighted summary gives 45.57% accuracy and macro-F1 0.3472 for the selected model; it is also descriptive, without a claim of nationally representative model performance.

All models' precision/recall/F1, confusion matrices, prediction counts, ROC-AUC, average precision, Brier score, log-loss, weighted summaries and cluster intervals are in [NHAMCS_BENCHMARK_RESULTS.json](NHAMCS_BENCHMARK_RESULTS.json). The strong class imbalance, excluded unknown labels, heterogeneous urgency recording and limited performance on rare classes prevent interpreting the highest raw accuracy as a useful clinical triage replacement.

## Project changes and verification

| File | Change |
|---|---|
| `backend/ml/data/prepare_nhamcs.py` | Official archive download/read, reviewed intake allowlist, sentinel/unit handling, native target and provenance. |
| `backend/ml/training/nhamcs_models.py` | Seven fixed native models; isolated neural preprocessing of coded reasons. |
| `backend/ml/training/nhamcs_benchmark.py` | Temporal model selection, past-year refits, held-out-year metrics, descriptive weighting and hospital-code intervals. |
| `backend/ml/evaluation/report_nhamcs.py` | Recreates the accuracy and confusion-matrix figure. |
| `backend/ml/data/ktas.py` | Explicitly rejects native NHAMCS labels from expert-KTAS training. |
| `backend/tests/test_nhamcs.py`, `backend/tests/test_ml.py` | Temperature/sentinel handling, age provenance, temporal isolation, native schema, neural preprocessing and label-scale checks. |

The seven models and test prediction file are saved under ignored `output/datasets/nhamcs_2019_2022/research_models/`. They use **nhamcs-native-v1**, target **nhamcs_immediacy**, and model version **nhamcs-research-1.0**. The original 1,267-row KTAS CSV, active version 3.0.0 artifacts, UI fields, workflow rules and deployment remain unchanged. NHAMCS results cannot be compared as the same task as the existing KTAS scores.

From `backend`:

```powershell
python -m ml.data.prepare_nhamcs
python -m ml.training.nhamcs_benchmark
python -m ml.evaluation.report_nhamcs
python -m pytest -q
```

No new mandatory runtime dependency is required; optional plotting uses matplotlib. Measured runtime versions are saved in the JSON. **138 backend tests passed.** All seven source models load, clone and produce valid probabilities in a fresh Python process; both previous active/standalone KTAS artifacts retain their hashes and still predict. [Artifact verification](NHAMCS_ARTIFACT_VERIFICATION.json).
