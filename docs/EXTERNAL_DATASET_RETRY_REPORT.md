# Another dataset search and completed training experiment

Follow-up: [Yale dataset and activation/optimizer experiments, 4 November](NEURAL_ACTIVATION_OPTIMIZER_REPORT.md). Yale was subsequently acquired and trained, updating the candidate-only status recorded below.

Completed 3 November 2026. I found and downloaded a new open Iranian emergency-department dataset, trained a real neural network on its original triage grades, and tested whether its learned hidden representations help RAKSHA's expert-KTAS model. **Transfer improved urgent recall and macro-F1, but reduced exact accuracy and increased undertriage. The active model remains unchanged.**

## New dataset acquired

[BaniHassan et al., Data in Brief 2024](https://doi.org/10.1016/j.dib.2024.110827) describes an ED dataset from Isfahan, Iran. The original [Mendeley Data release, version 1](https://data.mendeley.com/datasets/vhzyyktrz5/1), DOI 10.17632/vhzyyktrz5.1, is CC BY 4.0. Attribution: Zohreh BaniHassan, MohammadReza Kazemi, Majid Jangi and Hamed Tabesh. The repository contributor is listed as z bani. This work adapts the intake fields, filters unsupported ages, removes duplicate imported intake rows and masks unsupported measurements; original native triage grades are preserved.

Downloaded and SHA-256 verified against the repository's public file metadata:

| File | Released size | Role |
|---|---:|---|
| `ED_triage.csv` | 143,582 rows, 28 columns | Source intake data for this experiment. |
| `ED_admission.csv` | 143,280 rows, 26 columns | Profiled for identifier semantics; not joined into model inputs. |
| `Tables Descriptions.docx` | 14,074 bytes | Source category dictionary; does not establish expert KTAS labels. |

Originals and derived data stay under ignored `output/datasets/iran_ed_2024/`. Exact URLs, byte hashes, licence and import quality counts are in [IRAN_ED_IMPORT_PROFILE.json](IRAN_ED_IMPORT_PROFILE.json). These files are public de-identified source data; none are new RAKSHA patient records.

The importer retained **134,646 records aged 16–120**, excluding 8,708 unsupported-age records and 228 duplicate adult imported intake rows. Native grade counts are **1=9,919; 2=78,334; 3=32,059; 4=14,322; 5=12**. The released dictionary does not establish that `TriageGrade` is expert KTAS or document an ESI crosswalk, so the target is explicitly named **iran_triage_grade**, scale **IRAN_SOURCE_TRIAGE_GRADE**.

## Quality findings that affect usefulness

| Measurement | Missing in adult import |
|---|---:|
| Temperature | 99.90% |
| Systolic BP | 82.30% |
| Diastolic BP | 82.08% |
| Respiratory rate | 76.84% |
| Heart rate | 75.55% |
| SpO2 | 73.79% |
| Pain score | 7.37% |

All native grade-1 records lack the five core vitals above; almost all also lack pain ratings. By comparison, grade-3 SpO2 is recorded in about 99.78% of records. Measurement availability is strongly associated with the assigned grade, so a high source score can reflect documentation practices. It does not establish transferable clinical judgement.

The source complaints were mapped to ICD-10 codes, rather than the English complaint text used in RAKSHA. These codes are excluded from the encoder. Temperature is excluded because it is almost entirely missing and its units are not explicit in the released dictionary; observed values of 35–40 are consistent with Celsius. Action/status flags such as `NeedFastExecute`, `CriticalStatus`, procedural flags and specialist referral are excluded, along with discharge outcomes, services and diagnosis information. No missing measurements or expert labels are invented.

## What was trained and transferred

1. Train a **7 → 16 → 8 → 5 ReLU neural network**, with Adam, on original source grades. Seven inputs: age, SpO2, respiratory rate, heart rate, systolic BP, diastolic BP and pain score. Median imputation and scaling learn only from the source training partition; no missing-indicator features or synthetic rows are added.
2. Group repeated source encounter keys and identical encoder-input signatures into connected components before splitting. Train on **88,545** rows, select epoch count on **16,840**, and evaluate once on **29,261**. These are encounter/signature groups, not proven distinct patients. The published admission identifiers are unique per admission and cannot establish stable patient identity.
3. Early stopping selects **epoch 28** out of 35 searched epochs, with a predeclared maximum of 50 and patience of 7. The source test accuracy is **86.63%**, versus **61.72%** for the source-training majority-class prediction. Macro-F1 is **0.5191**. Recall is **zero for native grades 1 and 5**; grade 5 has only three test examples. This network is unsuitable as a clinical triage service despite the headline accuracy.
4. **Discard the source classification head.** Retain only the numeric preprocessing and two hidden layers, giving a frozen **7 → 16 → 8** representation. It exports eight learned numeric features, with no source probability, target or output-head weights. It never refits on KTAS labels.
5. Add these eight features internally alongside RAKSHA's existing 11 raw inputs. Fit a fresh KTAS classifier exclusively on the original 1,267 expert-KTAS records. Text vocabulary, normal input preprocessing and scaling of the eight features fit inside each KTAS training partition, including the neural network's inner early-stopping split.
6. Compare three variants fixed before running: existing inputs alone, same-size **random hidden features** using identical source-training preprocessing, and **source-trained hidden features**. The random control tests whether gains come from external supervised learning rather than simply adding nonlinear features.

No Iranian grade is renamed or combined with KTAS. Both the importer and KTAS loader enforce this separation. UI intake fields and independent rule-based workflow risk remain as before; all new features are computed internally in research candidates.

## Results on the current KTAS data

Each variant selects among the same three fixed configurations using training-only CV: LR C=10, balanced LR C=1 and the partially resampled 16/8 neural network. Comparisons use identical 3 outer grouped folds and 3 inner folds, with input-signature overlap excluded. No source holdout or KTAS outer labels choose hyperparameters.

| Variant | Nested exact accuracy | Nested macro-F1 | Urgent KTAS 1/2 recall | Undertriage |
|---|---:|---:|---:|---:|
| Current inputs | **63.85%** | 0.5703 | 60.57% | 19.42% |
| Random hidden features | 60.93% | 0.5428 | 63.41% | **19.18%** |
| Iranian-source hidden features | 63.14% | **0.5823** | **67.89%** | 20.60% |

Compared with current inputs, source-trained features change exact accuracy by **−0.71 percentage points**, urgent recall by **+7.32 points**, and undertriage by **+1.18 points**. They outperform the random-feature control on accuracy and macro-F1, but these reused-data comparisons do not establish independent clinical improvement or statistical significance.

![Grouped KTAS transfer experiment](figures/external_transfer.png)

The original development holdout has been inspected in earlier work. Two overlapping training signatures are purged, leaving 1,011 training and 254 development rows:

| Variant | Training-CV selected model | Development accuracy | Separately trained KTAS neural accuracy |
|---|---|---:|---:|
| Current inputs | LR C=10 | **69.29%** | **66.14%** |
| Random hidden features | Balanced LR C=1 | 64.57% | 63.39% |
| Source-trained hidden features | Balanced LR C=1 | 64.96% | 63.39% |

The KTAS neural network has 39 transformed inputs without transfer and 47 with transfer, followed by 16/8 hidden units and five native KTAS outputs. The external encoder stays frozen. These are additional trained candidates, not replacements for the saved active model.

Source-only hospital-transfer selection also shows limitations:

| Variant | Held-out hospital 1 accuracy / urgent recall | Held-out hospital 2 accuracy / urgent recall |
|---|---:|---:|
| Current inputs | 45.20% / 20.93% | 54.40% / 61.88% |
| Random hidden features | 47.53% / 23.26% | 52.50% / 59.38% |
| Source-trained hidden features | 36.05% / 36.05% | 54.58% / 60.00% |

Poor hospital-1 transfer, increased undertriage, severe source missingness and sparse source grade 5 prevent promoting the transferred candidate. The current model's **69.29% development and 63.85% nested accuracy remain the reported active-model figures**.

Exact configurations, losses, fold selections, predictions, per-class metrics and source partition hashes: [EXTERNAL_TRANSFER_RESULTS.json](EXTERNAL_TRANSFER_RESULTS.json).

## Other new sources reviewed

| Source | Decision |
|---|---|
| [Hong et al.'s original Yale release](https://github.com/yaleemmlc/admissionprediction), [paper](https://doi.org/10.1371/journal.pone.0201016) | Public processed data with 560,486 visits and 972 variables, including ESI. Valid future research candidate; not downloaded or trained here. Its original task predicts admission, and the README does not give a separate dataset licence. This run selected the explicitly CC-BY Iranian intake release. |
| [Korean ED conversation study / AI-Hub](https://pmc.ncbi.nlm.nih.gov/articles/PMC12081756/) | Relevant KTAS conversation data, but registration and request/permission procedures apply. No unrestricted files acquired. |
| [Imam-Reza HAI release](https://zenodo.org/records/21777046) | Admission/first-day infection task with unclear intake timing and contradictory code/data licence metadata. Not selected for intake triage. |
| [Kaiyow0 augmented KTAS](https://huggingface.co/datasets/Kaiyow0/triage-ai-dataset) | Card reports 561 cleaned source records plus 7,800 synthetic examples. Does not establish additional independent patients; not selected as real-world validation. |

Details are added to [dataset_catalog.json](../backend/ml/data/dataset_catalog.json). No outside researcher was contacted, no account created and no gated-access requirements bypassed.

## Where the project changed

| File | Change |
|---|---|
| `backend/ml/data/prepare_iran_ed.py` | Explicit source intake importer, native-grade target, adult filtering, duplicate removal, measured-value validation and provenance. |
| `backend/ml/preprocessing/transfer.py` | Cloneable frozen hidden-layer transformer; stores numeric state only, without the source classifier head. |
| `backend/ml/training/external_transfer.py` | Source neural training, grouped splits, random control, nested KTAS and hospital-transfer experiments, separate research artifacts. |
| `backend/ml/preprocessing/pipeline.py` | Optional internal encoder branch; default current-model pipeline unchanged. |
| `backend/ml/training/neural_network.py` | Optional frozen features inside isolated early-stopping/refit preprocessing; backwards-compatible inference for existing artifacts. |
| `backend/ml/training/dataset_robustness.py` | Shared audit helper accepts the optional frozen encoder. |
| `backend/ml/data/ktas.py` | Explicit rejection of Iranian native grades in KTAS training/evaluation. |
| `backend/tests/test_external_transfer.py`, `backend/tests/test_ml.py` | Source filtering/label separation, grouping, absence of output-head transfer, frozen-state cloning and neural validation isolation. |
| `backend/ml/evaluation/plot_external_transfer.py` | Recreates the figure from stored results. |

Six KTAS research artifacts (selected and neural models for three variants), the native source network and both encoders are saved under `output/datasets/iran_ed_2024/research_models/`, ignored by Git. Model version for these candidates is **3.1.0-research**; the active artifacts remain **3.0.0**.

## Reproduce and validation

Run from `backend` using the official downloaded source file:

```powershell
python -m ml.data.prepare_iran_ed --source ../output/datasets/iran_ed_2024/ED_triage.csv --output ../output/datasets/iran_ed_2024/source_intake.csv
python -m ml.training.external_transfer
python -m ml.evaluation.plot_external_transfer
python -m pytest -q
```

The optional plot requires matplotlib. All training uses the existing CPU/scikit-learn environment; no new mandatory runtime dependency was added. **114 backend tests passed.** Both previous active/standalone artifacts have unchanged SHA-256 hashes and still predict in a fresh Python process. All six newly trained KTAS candidate artifacts also load and predict successfully. Verification hashes: [EXTERNAL_TRANSFER_ARTIFACT_VERIFICATION.json](EXTERNAL_TRANSFER_ARTIFACT_VERIFICATION.json). The original KTAS data hash is unchanged.
