# RAKSHA accuracy improvements: final report

Implemented in sequence on 3 November 2026 using only the existing 1,267-record KTAS dataset, as requested. Model version **3.0.0**, input schema **ktas-v2**.

Follow-up: [external dataset search and missingness audit](DATASET_SEARCH_REPORT.md). Public sources were subsequently downloaded and reviewed in isolation; no external records have been merged into this training set and this model remains active.

The selected research model is **lr_c10_original** (logistic_regression). The separately trained neural model is **mlp_partial**. Both artifacts are saved. Selection used training-fold scores; development results did not choose the model.

## Measured results, one step at a time

| Stage | Development accuracy | Macro-F1 | Recall of levels 1–2 together | Under-triage rate |
|---|---:|---:|---:|---:|
| Previous five-input neural network | 26.38% | 0.2411 | 65.31% | 32.68% |
| 1. Complaint text + BP | 59.06% | 0.5823 | 79.59% | 17.32% |
| 2. Pain, mental status + injury | 64.57% | 0.5721 | 81.63% | 18.50% |
| 3–4. Tuned richer neural network | 66.14% | 0.5395 | 69.39% | 13.78% |
| Selected overall model | 69.29% | 0.6363 | 67.35% | 14.57% |

The fixed development holdout contains 254 records previously inspected in earlier work. Its input-signature duplicates were removed from training: **2 rows purged**, leaving **1011 training rows**, with **0 shared signatures**. The prior five-input baseline used 1,013 training records and had those overlaps; comparisons are descriptive development results.

The selected overall model improved development accuracy from 26.38% to 69.29%; macro-F1 changed from 0.2411 to 0.6363. The richer neural model achieved 66.14% accuracy and 0.5395 macro-F1. The report retains class-specific results rather than treating overall accuracy as sufficient.

## 1. Chief complaint and blood pressure

Added systolic/diastolic BP and English chief-complaint text to model inputs and the API/sync payload. Character TF-IDF ngrams (3–5 characters, maximum 512 features) encode complaint wording and abbreviations. Vocabulary is fitted only on training rows. The neural model compresses text to up to 16 SVD dimensions fitted within its training split. Numeric imputation/scaling and missing indicators are learned in training folds.

The stage compared original-distribution Logistic Regression, class-balanced Logistic Regression and the existing fully balanced MLP. The winner was lr_c1_balanced, chosen by CV rather than its development score.

## 2. Pain, mental status and injury

Reviewed the unchanged original KTAS codebook. Mental codes map to ALERT, VOICE, PAIN and UNRESPONSIVE; injury codes 1/2 map to NO/YES. Added matching form fields, canonical API categories, recorded pain score 0–10, persistence, record reload and offline replay. Missing values stay missing or UNKNOWN; zero pain rating stays distinct from an absent rating.

**Pain coding discrepancy:** the codebook lists 1=pain and 2=non-pain, but released records contain 0/1. Undocumented 0 stays UNKNOWN. Pain-presence context is retained in records but excluded as a predictor pending source clarification. Pain score is still used when recorded. No new clinical values or target labels were invented.

Only 11 explicit intake predictors are used: age, SpO2, RR, temperature, HR, systolic BP, diastolic BP, pain score, mental status, injury and chief complaint. Expert/nurse labels, diagnosis, disposition, length of stay, error group, mistriage, site and row identifiers are excluded from predictors.

## 3. Class-balancing comparison

Tested original exposure (0), halfway minority oversampling (0.5), and equal-class exposure (1) using the same MLP configuration and training-only folds. Sampling repeats existing training observations; it does not synthesize patient values. Inner validation remains unresampled.

| Balancing strength | CV selection score | CV accuracy | CV macro-F1 |
|---|---:|---:|---:|
| 0.5 | 0.5845 | 57.96% | 0.5200 |
| 1.0 | 0.5694 | 53.91% | 0.4939 |
| 0.0 | 0.5141 | 61.33% | 0.4142 |

The selected neural configuration uses strength 0.5.

## 4. Tuning and stronger evaluation

Declared 11 configurations before the run: four Logistic Regression regularization/weight variants, Random Forest, Histogram Gradient Boosting, and five MLP variants spanning three architectures, two learning rates, two L2 strengths and three balancing strengths. The bounded search uses 3-fold inner CV by default.

The research selection objective is **0.4 macro-F1 + 0.3 accuracy + 0.3 recall of levels 1–2 together**. This differs from the older blend, so old and new CV selection scores should not be compared directly. These weights are not clinically validated operating criteria.

| Configuration | Mean CV objective | CV SD | CV accuracy | CV macro-F1 |
|---|---:|---:|---:|---:|
| lr_c10_original | 0.6029 | 0.0487 | 65.09% | 0.5773 |
| hgb_balanced | 0.5930 | 0.0295 | 62.71% | 0.5208 |
| rf_balanced | 0.5928 | 0.0457 | 60.05% | 0.5252 |
| lr_c1_balanced | 0.5918 | 0.0450 | 58.07% | 0.5258 |
| mlp_partial | 0.5845 | 0.0083 | 57.96% | 0.5200 |
| mlp_wider_regularized | 0.5841 | 0.0239 | 59.34% | 0.5047 |
| mlp_full | 0.5694 | 0.0158 | 53.91% | 0.4939 |
| lr_c1_original | 0.5606 | 0.0430 | 63.71% | 0.5085 |
| mlp_small_regularized | 0.5514 | 0.0086 | 60.93% | 0.4988 |
| mlp_original | 0.5141 | 0.0342 | 61.33% | 0.4142 |
| lr_c01_original | 0.5040 | 0.0301 | 62.32% | 0.4653 |

### Nested evaluation

Ran **3 outer × 3 inner folds**. Each outer fold repeats the complete candidate selection using only its training rows. Text vocabulary, SVD, imputation, scaling, neural epoch selection and resampling exclude outer validation rows. Identical full intake signatures stay in one fold; supplied pseudonymous patient groups are used when available. All recorded outer group overlaps are zero.

Aggregated outer predictions: **63.85% accuracy**, **0.5703 macro-F1**, **60.57% recall of levels 1–2**, and **19.42% under-triage**. These estimates are more conservative than the reused development holdout. They still describe the same Korean research population and cannot prove patient independence without stable identifiers.

### Hospital-transfer evaluation

For each held-out hospital, selected and fitted a model using only the other hospital. Shared input signatures were purged from its training source. This improves the earlier exploratory site check, which reused global selection.

| Held-out hospital group | Source-only selected model | Accuracy | Macro-F1 | Source rows purged |
|---|---|---:|---:|---:|
| 1 | lr_c10_original | 45.20% | 0.3749 | 0 |
| 2 | lr_c1_balanced | 54.40% | 0.4725 | 0 |

The lower site-transfer results show that improved development scores do not establish reliable transfer to another setting.

### Rare urgent cases and tradeoffs

Exact level-1 recall on the development holdout is **60.00%**, based on only five cases, compared with 80.00% for the previous MLP. Nested evaluation level-1 recall is **57.69%** across 26 cases; its 95% interval is [0.3895, 0.7446]. Review this tradeoff explicitly. Higher overall accuracy does not establish better performance for every urgency class. Probabilities remain uncalibrated.

## Neural-network implementation

Best neural raw inputs: 11 fields. Actual transformed architecture: **39 → 16 → 8 → 5**, including numeric/missing indicators, one-hot categories and text projection. Parameter count: **821**. The best configuration uses hidden layers [16, 8], L2 0.01, learning rate 0.001 and balancing 0.5.

Its epoch search used 859 inner-training and 152 validation rows, searched 62 epochs, chose epoch 42, and refitted fresh preprocessing/weights on 1011 training records for that epoch count. The maximum search is 250 epochs with patience 20 for these experiments. Complete loss histories and per-class metrics are in the JSON results.

## 5. Future data readiness

Used current KTAS only, as directed; no additional records were added. Added a header-only intake template, metadata template and validated import command. Imports require documented expert KTAS labels, explicit Celsius units, reviewer, population and usage authorization. The validator rejects incompatible scales, direct identifying columns, invalid numeric fields and contradictory pain answers; it preserves labels and unknowns and exports to a separate file without automatic merge or deployment. Pseudonymous patient groups can support future patient-independent validation.

This prepares future data collection/import; it does not replace obtaining consented, representative expert-labelled records. The dataset remains 1,267 rows with only 26 level-1 cases.

## Application behavior and workflow guardrails

The assessment form now records BP, pain presence/rating, AVPU mental status and injury, and sends them consistently online and offline. Stored input snapshots retain these fields. Fractional age is preserved during sync; missing age comes from the actual patient record rather than an invented adult default. New categorical fields default to UNKNOWN, not a normal finding.

KTAS predictions stay separate from rule-based workflow risk. Added independent non-alert AVPU guards so an unresponsive record cannot receive LOW workflow risk, and voice/pain-only responses receive urgent review. The rule version is respiratory-v1.3-context. This is a prototype adaptation informed by the [WHO/ICRC/MSF IITT](https://cdn.who.int/media/docs/default-source/integrated-health-services-%28ihs%29/csy/iitt/iitt_adult.pdf); clinical protocol validation remains outstanding. There is no automatic mapping of the model's KTAS outputs to RAKSHA workflow categories.

Children aged 15 or younger, known pregnancies, incompatible artifacts and failed inference retain rule fallback. English complaint text is the supported research input; multilingual clinical NLP is not validated.

## Files changed

| Area | Files |
|---|---|
| Reviewed source conversion | backend/ml/data/prepare_ktas.py, ktas.py, ktas_triage.csv, ktas_provenance.json |
| Rich schema and preprocessing | backend/ml/preprocessing/features.py, pipeline.py |
| Balancing, tuning and evaluation | backend/ml/training/neural_network.py, experiments.py, train.py; backend/ml/evaluation/metrics.py |
| Model serving | backend/ml/inference/loader.py |
| API and offline input flow | backend/app/schemas.py, services/triage.py, services/sync.py; src/store/backend.ts |
| Form and record display | src/pages/FieldWorker.tsx, src/components/KTASResult.tsx, src/lib/types.ts, src/lib/triage.ts |
| Future data import | backend/ml/data/import_records.py, new_records_template.csv, new_records_metadata.template.json |
| Verification | backend/tests/test_intake_improvements.py, test_ml.py, test_neural_network.py |
| Report and chart | backend/ml/evaluation/report_improvements.py; docs/KTAS_IMPROVEMENT_RESULTS.json |

## Saved outputs and reproduction

Active selected pipeline: backend/ml/models/triage_model.joblib. Separate best neural pipeline: backend/ml/models/ktas_neural_network.joblib. Working metrics and improvement_report.json remain gitignored; exact measured results are copied to [KTAS_IMPROVEMENT_RESULTS.json](KTAS_IMPROVEMENT_RESULTS.json).

From backend:

```powershell
python -m ml.training.train --jobs 1
python -m ml.evaluation.evaluate
python -m ml.evaluation.evaluate --artifact ml/models/ktas_neural_network.joblib
python -m ml.evaluation.report_improvements --plot
python -m pytest -q
```

Future import after review:

```powershell
python -m ml.data.import_records --data records.csv --metadata reviewed_metadata.json --output ml/data/reviewed_new_records.csv
```

Run npm run build from the repository root. Restart a running backend to reload the artifact. Train inside Docker if serving there; local training used sklearn 1.8.0 and Python 3.14.0, while Docker pins its own versions. Apply the earlier KTAS metadata migration if upgrading an existing database; this change stores added observations in the existing JSON snapshot.

Independent clinical validation, source pain-code clarification, larger representative data and calibrated probability evaluation remain outstanding. No running application database was changed.

Verification: **94 backend tests passed**.

TypeScript checking and the Vite production build passed.
