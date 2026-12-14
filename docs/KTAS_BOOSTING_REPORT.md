# KTAS boosting and neural fusion experiment

Completed 9 November 2026.

**Requested outcome:** at least 95% exact five-level expert-KTAS accuracy. **Measured:** selected-model development accuracy 72.05%; complete nested-selection accuracy 68.11%. The selected model did not reach 95% on development; the nested selection procedure did not reach 95%. All results are reported, including failures. No serving model was replaced.

## Data and task

The experiment uses all 1,267 records from Moon et al. (2019), [original expert-labelled KTAS source](https://doi.org/10.1371/journal.pone.0216972), under CC BY 4.0. Target: original `ktas_expert` levels 1-5. Inputs: age, oxygen saturation, respiratory rate, temperature, heart rate, systolic/diastolic pressure, pain score, mental status, injury and English chief complaint. No ESI/Danish/NHAMCS labels, outcomes, hospital IDs, source rows or other metadata enter predictors.

Dataset SHA256: `0d06341273a5906e22eabaeefdf3444ce3974e38b6dc51388a903a8f62ad2c23`. The existing split contains 1011 training records after 2 overlap removals and 254 development records. Both this split and the whole source have been inspected in prior experiments. Nested evaluation here is exploratory reuse, not a new independent test. Exact intake signatures are grouped because stable patient IDs are unavailable.

## New techniques

The initial seven-model/eleven-policy attempt included CatBoost. Its training-selected CatBoost/XGBoost/neural blend scored 74.02% on development, but repeated checkpoint reloads failed with a Windows native access violation (exit 3221225477 / 0xC0000005). Some isolated reloads succeeded, so one successful reload was insufficient evidence of reliability. The underlying native-library cause remains unconfirmed. Those artifacts are retained only as failed experiments and excluded from the completed model comparison. A new protocol fixed four base models (three XGBoost variants and the neural control) and eight policies. The results below refer to this completed XGBoost/neural experiment. The same reused development data had already been inspected; this is exploratory follow-up.

[CatBoost](https://catboost.ai/docs/en/references/training-parameters/common) supplies ordered boosting and native categorical processing. Two configurations use native unigram bag-of-words complaint features, numeric missing values, categorical mental/injury fields, the existing clinical signal features and arithmetic BP/heart-rate interactions. A third uses fold-fitted character TF-IDF/SVD. Ordered and plain boosting, tree depth and L2 regularization are fixed configuration differences. Text dictionaries are fitted on training rows only; no supervised text feature calculators are used.

[XGBoost](https://xgboost.readthedocs.io/en/stable/parameter.html) supplies regularized histogram tree boosting. Three configurations compare depth 2/4/3 and capped square-root inverse-frequency sample weights. Numeric imputation/scaling and complaint TF-IDF/SVD are refitted inside each training partition. The remaining base model in the completed experiment is the existing grouped-stopping tanh 128/64 neural control. Four additional policies average fixed, class-aligned combinations of these models. No learned meta-model or test-derived weights are introduced.

Configurations are fixed before training. Model selection maximizes exact training-fold accuracy; macro-F1, then urgent recall break ties. The 254 development labels do not choose the policy. The full procedure is repeated within each of three grouped outer folds, with three inner folds choosing the model. Each hospital evaluation also chooses/fits using only the other hospital. Urgent recall and less-urgent prediction errors are retained alongside accuracy. Predictions always cover every evaluated record; there is no exclusion of difficult cases, change to the labels or substitution of training accuracy for evaluation accuracy.

## Development comparison

Training-fold-selected policy: **`three_xgboost_neural_mean`**. Its full-training accuracy is 92.09%. The strongest observed development policy was `regularized_xgb_neural_mean` at 73.62%; the policy was not reselected using that development result.

| Policy | Development accuracy | Macro-F1 | KTAS 1/2 recall | Less-urgent predictions |
|---|---:|---:|---:|---:|
| regularized_xgb_neural_mean | 73.62% | 0.6463 | 65.31% | 12.20% |
| xgb_shallow_d2 | 73.23% | 0.6634 | 57.14% | 14.17% |
| xgb_neural_mean | 72.83% | 0.6554 | 67.35% | 11.42% |
| xgb_regularized_d4 | 72.44% | 0.6477 | 55.10% | 14.57% |
| three_xgboost_neural_mean (selected) | 72.05% | 0.6438 | 61.22% | 14.17% |
| three_xgboost_mean | 72.05% | 0.6279 | 57.14% | 14.17% |
| xgb_weighted_d3 | 70.87% | 0.6213 | 59.18% | 13.78% |
| neural_control | 68.90% | 0.6337 | 77.55% | 13.78% |

The selected policy correctly predicted 183/254 development records. At least 242/254 would be needed for 95%.

Relative to the neural control, the selected policy raised development accuracy from 68.90% to 72.05%, but urgent-case recall fell from 77.55% to 61.22%. The higher accuracy therefore does not establish a better clinical triage model. Hospital performance below further limits promotion.

## Nested and hospital checks

The complete nested selection procedure correctly predicted **863/1267 (68.11%)**. Macro-F1: 0.6059; urgent recall: 60.98%; less-urgent prediction rate: 16.57%. Reaching 95% would require at least 1204 correct predictions. Fixed-policy outer results in the JSON are descriptive comparisons; the overall result uses the policy selected separately within each outer fold.

| Outer fold | Training-only selected policy | Accuracy | Urgent recall |
|---|---|---:|---:|
| 1 | three_xgboost_neural_mean | 66.35% | 59.76% |
| 2 | three_xgboost_neural_mean | 68.01% | 54.88% |
| 3 | xgb_neural_mean | 69.98% | 68.29% |

| Held-out hospital | Source-only selected policy | Accuracy | Urgent recall | Less-urgent predictions |
|---|---|---:|---:|---:|
| 1 | three_xgboost_neural_mean | 58.72% | 47.67% | 15.70% |
| 2 | xgb_neural_mean | 46.46% | 11.25% | 44.73% |

![KTAS development and nested comparison](figures/ktas_boosting.png)

## Interpretation

A larger search cannot guarantee a chosen accuracy. More iterations, stronger model capacity or repeated searches may memorize this small source without improving predictions for new patients. The rarest KTAS level has only 26 source records, key intake information is missing, and measurement availability differs strongly between the two hospitals. No fixed performance ceiling has been proved; these experiments simply do not provide evidence for the requested 95%. Training and development results must not be presented as clinical validation.

Further gains should be evaluated using additional expert-labelled intake cases and a locked patient/site test, with labels and complaint/context fields matching the intended KTAS task. An abstaining model plus clinician review could be a different operating approach, but subset accuracy would not meet the current full-population 95% requirement. This experiment does not claim that outcome.

## Files and verification

- `backend/ml/training/boosted_intake.py`: CatBoost/XGBoost intake wrappers, native text transforms and fixed neural/boosting fusion.
- `backend/ml/training/boosting_experiments.py`: grouped selection, nested/hospital evaluation, checkpoint roundtrip and serving-hash checks.
- `backend/ml/training/requirements-boosting.txt`: optional pinned research dependencies; backend serving dependencies are separate.
- `backend/ml/evaluation/report_boosting.py`: aggregate report and plot.
- `backend/ml/evaluation/verify_boosting.py`: fresh-interpreter checkpoint verification, checked repeatedly for the completed XGBoost/neural artifact.
- `backend/tests/test_boosted_intake.py`: input/target separation, train-only vocabulary and medians, class-aligned probabilities and saved-model checks.
- `output/datasets/ktas_xgb_neural/`: completed local research checkpoint, protocol, selection records and predictions (ignored by git).

The first sequential run was stopped for computational latency before model scores were compared. The same predeclared configurations were restarted using three isolated workers. Its later native checkpoint failure caused the XGBoost-only follow-up described above. The original partial logs/protocols and failed CatBoost checkpoint were retained. Each individual model uses one thread. External packages are local research dependencies; no backend installation or deployment was performed.

From `backend/` with the optional research packages installed:

```powershell
python -u -B -m ml.training.boosting_experiments --output-dir ../output/datasets/ktas_xgb_neural --xgboost-only --jobs 3
python -B -m ml.evaluation.report_boosting --results ../output/datasets/ktas_xgb_neural/results.json --docs-dir ../docs
```

For local packages in this workspace, add `--package-dir ../output/dataset_readers` to the training command. Re-runs require a fresh output directory and remain exploratory reuse. The selected checkpoint reproduced all 254 development probabilities exactly after reload. Both serving artifact hashes remained unchanged. See `KTAS_BOOSTING_VERIFICATION.json` for test and artifact verification.
