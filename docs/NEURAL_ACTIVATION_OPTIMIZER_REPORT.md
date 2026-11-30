# Dataset activation and optimizer experiments

Completed 4 November 2026. I acquired Yale's public ED dataset and trained six neural configurations using **ReLU, tanh and sigmoid**, each with **Adam or momentum SGD**. I also compared the same six configurations on native KTAS, with and without frozen Yale features. **Sigmoid + Adam improves the reused development result over the previous neural network, but none of the new selection procedures surpasses the current classical model's grouped nested accuracy. The active model remains version 3.0.0.**

## Another dataset actually acquired

The original [Hong, Haimovich and Taylor author release](https://github.com/yaleemmlc/admissionprediction), accompanying [PLOS ONE 2018](https://doi.org/10.1371/journal.pone.0201016), contains **560,486 ED visits and 972 variables**. The authors also archived the release at [Zenodo](https://zenodo.org/records/1308993) and request citation of the paper. A separate dataset licence is not explicitly stated; original and derived patient-level files remain local and ignored by Git.

Downloaded original `Results/5v_cleandf.RData` at pinned commit `80185fe29b454d8636c568a0309111e20634a380`. Verified its Git blob SHA-1 and recorded SHA-256 `02f69ee4fa21d18c738de0ac10502cd8b7c716fe740fe1c00a77ad90f1b493b2`. The importer reads nine allowlisted columns through a selective RData parser, rather than loading all 972 columns into memory.

The import retains **558,018 labelled records aged 16–120**. It excludes 2,457 missing ESI labels and 11 unsupported-age labelled rows. Native ESI counts: **1=5,270; 2=163,525; 3=236,229; 4=125,003; 5=27,991**. The public dataframe has no stable patient IDs; `pid` is not used as an identifier. Site, source row and signature grouping stay metadata, never predictors.

Seven shared numeric inputs are used: age, SpO2, respiratory rate, temperature, heart rate, systolic BP and diastolic BP. Fahrenheit temperature is converted to Celsius. The source has already removed some readings using its own outlier rules, including SpO2 >=100, which cannot be recovered. Missing proportions in the import are SpO2 48.27%, RR 30.23%, temperature 32.46%, HR 29.44%, systolic BP 29.77% and diastolic BP 29.80%.

Important timing limitation: the authors' scripts average measurements taken **up to rooming**, rather than providing a guaranteed single initial-triage observation. This makes the source experiment an association/representation experiment rather than proof of an initial-triage ESI service. Historical diagnoses, labs, medications, disposition and the admission outcome are excluded. Released one-hot complaint categories are also excluded from this shared numeric encoder; no complaint text, pain rating, mental state or injury flag is invented.

Exact source profile, download URL and hashes: [YALE_ED_IMPORT_PROFILE.json](YALE_ED_IMPORT_PROFILE.json).

## Neural configurations and selection

Every candidate uses 16 and 8 hidden units, L2 alpha 0.01 and a five-class softmax output. Hidden activation and optimizer are actual network parameters, rather than labels attached after training. Sigmoid is scikit-learn's `logistic` hidden activation; it is distinct from the active logistic-regression model.

| Hidden activation | Optimizer | Learning rate | Momentum / Nesterov |
|---|---|---:|---|
| ReLU | Adam | 0.001 | Not applicable |
| ReLU | SGD | 0.01 | 0.9 / enabled |
| tanh | Adam | 0.001 | Not applicable |
| tanh | SGD | 0.01 | 0.9 / enabled |
| Sigmoid | Adam | 0.001 | Not applicable |
| Sigmoid | SGD | 0.01 | 0.9 / enabled |

These six configurations and three transfer policies were fixed before evaluation. They form a bounded comparison, not an exhaustive search for an optimal optimizer. The incremental epoch/validation procedure supports Adam and SGD; L-BFGS, RMSProp and AdamW are not implemented or claimed here.

## Results on native KTAS

The historical 254-record development split is retained. Two matching training signatures are purged, leaving **1,011 training rows**. Hyperparameters are selected with three grouped training-only folds using the existing research objective: 0.4 macro-F1 + 0.3 exact accuracy + 0.3 urgent KTAS 1/2 recall. Preprocessing and neural early-stopping validation remain isolated inside training folds. Early stopping allows up to 250 epochs, patience 20, with training-only half-resampling of minority classes.

With current inputs and no transfer, training-only CV gives:

| Hidden activation / optimizer | Mean CV accuracy | Mean CV macro-F1 | Composite selection score |
|---|---:|---:|---:|
| ReLU / Adam | 57.96% | 0.5200 | 0.5845 |
| ReLU / SGD | 56.09% | 0.4820 | 0.5470 |
| tanh / Adam | **60.24%** | 0.5280 | 0.5900 |
| tanh / SGD | 58.46% | 0.5312 | 0.5829 |
| Sigmoid / Adam | 59.84% | **0.5562** | **0.6062** |
| Sigmoid / SGD | 56.98% | 0.4898 | 0.5695 |

The predeclared composite score selects **sigmoid + Adam**. tanh + Adam has slightly higher mean CV exact accuracy. SGD does not outperform Adam in this fixed comparison.

The selected sigmoid network is **39 → 16 → 8 → 5**, with epoch count 195 selected on internal validation before a fresh full-training refit. Its development results are:

| Model | Development accuracy | Macro-F1 | Urgent 1/2 recall | Undertriage |
|---|---:|---:|---:|---:|
| Previous ReLU/Adam neural network | 66.14% | 0.5395 | 69.39% | **13.78%** |
| New selected sigmoid/Adam network | **67.72%** | **0.6009** | **75.51%** | 15.75% |
| Current active classical model, reference | **69.29%** | **0.6363** | 67.35% | 14.57% |

The sigmoid network gains 1.58 percentage points of development accuracy over the previous neural model, but increases undertriage by 1.97 points. These are reused development results, not an independent confirmation of improvement.

## Yale training and transfer

I trained all six **7 → 16 → 8 → 5** source networks on **100,000 Yale records**, with **96,994** separate validation rows and **110,953** test rows. The remaining source training-pool rows are not used because of a predeclared 100,000-row CPU training cap. Whole encoder-input groups are sampled using inputs only. Identical signatures stay within a partition; patient independence cannot be established from this public release.

Source numeric imputation/scaling learns only from the 100,000-row training sample. Source batches are 512, maximum epochs 50, patience 7, and the original class distribution is retained without resampling. Lowest ESI validation log-loss chooses the activation/optimizer and epoch. Source test labels choose nothing.

| Source activation / optimizer | Validation accuracy | Validation log-loss |
|---|---:|---:|
| tanh / Adam | **43.68%** | **1.1905** |
| tanh / SGD | 43.63% | 1.1920 |
| ReLU / Adam | 43.60% | 1.1925 |
| ReLU / SGD | 43.58% | 1.1935 |
| Sigmoid / Adam | 42.61% | 1.2119 |
| Sigmoid / SGD | 42.06% | 1.2236 |

The source winner is **tanh + Adam, epoch 50**, at the search limit. Its native ESI test accuracy is **45.37%**, macro-F1 **0.2242**, versus **42.47%** for predicting the source-training majority class. It has zero test recall for ESI 1 and 5. This is weak source performance and provides no basis for a clinical ESI deployment or a KTAS accuracy claim.

I discarded the ESI output head and transferred only the frozen **7 → 16 → 8 tanh layers**. The implementation preserves tanh in inference; it does not apply ReLU to tanh-trained weights. An equal-size random tanh encoder uses the same source-trained preprocessing as a control. New KTAS heads learn only from native expert-KTAS labels. No ESI labels or source probabilities become KTAS labels.

For each policy, the same six KTAS neural configurations are selected using training-only CV. Each outer grouped fold repeats the selection using only its own training records:

| Neural selection policy | Nested accuracy | Nested macro-F1 | Urgent 1/2 recall | Undertriage |
|---|---:|---:|---:|---:|
| No transfer | 57.77% | 0.5342 | 65.04% | 23.91% |
| Random Yale-scaled tanh features | 59.43% | 0.5416 | **67.89%** | **19.89%** |
| Yale-trained tanh features | **60.30%** | **0.5420** | 65.85% | 20.05% |
| Prior classical selection, reference | **63.85%** | **0.5703** | 60.57% | **19.42%** |

![Neural activation optimizer and dataset results](figures/neural_survey.png)

Yale features improve pooled nested neural-selection accuracy by **2.53 points** over no transfer, but do not reach the prior classical selection's 63.85%. The random-feature control accounts for much of the improvement. These results support retaining the current active model.

Full-development-training CV selects tanh/Adam for both transfer candidates. Each has 47 transformed inputs and development accuracy 64.17%, below the selected no-transfer sigmoid model's 67.72%.

Hospital transfer remains inconsistent. Models are selected using only the other hospital:

| Policy | Hospital 1 accuracy / urgent recall | Hospital 2 accuracy / urgent recall |
|---|---:|---:|
| No transfer | 35.47% / 23.26% | 37.82% / 70.00% |
| Random tanh features | 29.07% / 25.58% | 18.48% / 76.25% |
| Yale-trained tanh features | 31.98% / 25.58% | 55.27% / 55.00% |

All KTAS results reuse previously inspected data and contribute to many cumulative research comparisons. Signature grouping is only a partial safeguard; none establishes prospective patient-independent performance in RAKSHA's intended population.

## Implemented project changes

| File | Change |
|---|---|
| `backend/ml/data/prepare_yale_ed.py` | Pinned-release validation, selective nine-column RData reading, Fahrenheit conversion, native ESI export and provenance. |
| `backend/ml/data/requirements-readers.txt` | Optional pinned RData conversion dependencies, kept outside serving requirements. |
| `backend/ml/training/neural_network.py` | Configurable ReLU/tanh/sigmoid/identity and Adam/SGD; actual optimizer metadata; restores defaults when loading old artifacts. |
| `backend/ml/preprocessing/transfer.py` | Activation-aware frozen inference, including stable sigmoid; backwards-compatible old ReLU encoders. |
| `backend/ml/training/experiments.py` | Passes activation/solver settings through the model factory. |
| `backend/ml/training/dataset_robustness.py` | Accepts a fixed candidate list while retaining existing defaults. |
| `backend/ml/training/external_transfer.py` | Shared freezing preserves activation; source grouping accepts explicit feature names. |
| `backend/ml/training/neural_survey.py` | Reproducible source comparison, random control, nested KTAS selection and hospital transfer. |
| `backend/tests/test_neural_survey.py` | Executes all six combinations, verifies frozen activation math, old artifact compatibility, group caps, label isolation and selective reading. |
| `backend/ml/evaluation/report_neural_survey.py` | Recreates the comparison figure from measured results. |

The bundled KTAS CSV and active artifact files have not changed. New models are **3.2.0-research** and saved under ignored `output/datasets/yale_ed_2018/research_models/`: six native ESI source networks, a trained encoder, a random encoder, and three native KTAS neural candidates. No UI field, workflow rule, service default, database or deployment change is required or made.

## Reproduce and verification

From `backend`, after downloading the reviewed original author RData file:

```powershell
python -m pip install --no-deps --target ../output/dataset_readers -r ml/data/requirements-readers.txt
python -m ml.data.prepare_yale_ed --source ../output/datasets/yale_ed_2018/5v_cleandf.RData --output ../output/datasets/yale_ed_2018/source_intake.csv --reader-dir ../output/dataset_readers
python -m ml.training.neural_survey
python -m ml.evaluation.report_neural_survey
python -m pytest -q
```

Measured locally with Python 3.14.0 and scikit-learn 1.8.0; full runtime versions are recorded in the JSON. The backend dependency file pins scikit-learn 1.6.1, so reproduce training inside the intended serving environment before using a candidate there; the loader checks exact library compatibility. Optional plotting needs matplotlib. Serving dependencies have not been upgraded.

**128 backend tests passed.** Two existing active/prior artifacts retain their hashes and still load, clone and predict. The three new KTAS artifacts and six prior Iranian-transfer artifacts also pass compatibility checks. The original 1,267-row KTAS data hash is unchanged.

Exact configurations, partition hashes, losses, predictions and metrics: [NEURAL_SURVEY_RESULTS.json](NEURAL_SURVEY_RESULTS.json). Source-only details: [YALE_SOURCE_NEURAL_RESULTS.json](YALE_SOURCE_NEURAL_RESULTS.json). Inference and artifact checks: [NEURAL_SURVEY_ARTIFACT_VERIFICATION.json](NEURAL_SURVEY_ARTIFACT_VERIFICATION.json).
