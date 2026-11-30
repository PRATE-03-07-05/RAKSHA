# Larger dataset and new native-urgency models

Completed 10 November 2026 (Asia/Calcutta client date).

**Outcome:** expanded the official CDC cohort to **80,148 eligible visits** from 144,101 released visits. Final expanded training used **71,737 records**, compared with 27,620 in the recent-history control. On all 8,411 eligible 2022 cases, selected-model accuracy changed from **61.04% to 61.32%** (24 additional correct predictions). Immediate/emergent recall changed from **22.44% to 19.50%**. The 95% goal remains unmet; the larger history did not produce a substantial improvement or support model promotion.

## Bigger data actually used

The source is the [CDC/NCHS NHAMCS public-use emergency-department data](https://www.cdc.gov/nchs/nhamcs/documentation/index.html). Four new releases (2015-2018) extend the previous 2019-2022 source. All eight original SAS archives were obtained from the official CDC server, with URLs, byte counts and SHA256 hashes recorded. The new cohort is about 2.22 times the previous 36,031-record CDC cohort and about 63 times the 1,267-record KTAS cohort. It contains real released visits; no generated patients were added.

| Year | Released visits | Eligible labelled age-16+ visits |
|---|---:|---:|
| 2015 | 21,061 | 12,134 |
| 2016 | 19,467 | 11,174 |
| 2017 | 16,709 | 9,679 |
| 2018 | 20,291 | 11,130 |
| 2019 | 19,481 | 10,591 |
| 2020 | 14,860 | 8,090 |
| 2021 | 16,207 | 8,939 |
| 2022 | 16,025 | 8,411 |

Eligibility requires a documented IMMEDR category 1-5 and recorded/calculated age 16-120; records whose age derives from an imputed birth date are excluded. Missing vital signs do not exclude evaluation cases. Measured zeros are preserved; negative/special/out-of-range readings become missing. TEMPF's implied decimal is decoded before conversion from Fahrenheit to Celsius. Initial vital signs and patient reason-for-visit codes are the only predictors. Survey weights and masked hospital/encounter keys are metadata; outcomes, diagnoses, procedures, laboratory tests, waiting times and post-triage vitals are excluded.

**Target distinction:** `nhamcs_immediacy` is the native CDC IMMEDR category, not expert KTAS or a guaranteed ESI assignment. The [2015 codebook](https://ftp.cdc.gov/pub/Health_Statistics/NCHS/Dataset_Documentation/NHAMCS/doc15_ed.pdf) explains that some three-/four-level hospital systems are rescaled by CDC into these five categories. The project preserves released categories; it does not map them into expert KTAS or RAKSHA workflow risk. This experiment therefore does not change the measured accuracy of the existing KTAS model.

RAKSHA currently supplies free-text complaints rather than five native NHAMCS reason codes. These source models require the coded inputs; no unvalidated complaint-to-code mapping or form change was introduced.

## New fields and techniques

- **Five patient reasons:** previous source experiments imported RFV1-3. This adds RFV4/5, available as intake reasons. Primary and secondary roles remain distinct; repeated secondary reasons contribute counts. Full codes and their first three digits become symbolic tokens. Prefixes are string features, not invented diagnoses or English complaints.
- **Native-missing-value XGBoost:** depths 3 and 5, 400 rounds, learning rate 0.04, L2 10, L1 0.1, minimum child weight 5, subsampling/column sampling 0.85. Eight raw numeric columns retain NaN so the tree can learn split directions for missing readings. [Feature hashing](https://scikit-learn.org/stable/modules/generated/sklearn.feature_extraction.FeatureHasher.html) encodes reason tokens into 512 nonnegative columns. Dense matrices preserve explicit numeric zero separately from missing; hash collisions are possible.
- **Train-only coded-reason projections:** DictVectorizer, TF-IDF and 32-component SVD learn from each training partition. This compresses code co-occurrence; it is not a pretrained medical-language encoder. Numeric median imputation/missing flags and standardization are used by the linear/neural models. Future codes cannot expand the learned dictionary.
- **Neural models:** ReLU and weighted tanh networks with hidden layers 64/32, Adam learning rate 0.001, L2 0.3, batch 256, 80-epoch ceiling and patience 10. Weighted tanh uses square-root inverse-frequency loss weights, capped at four and normalized to mean one, with no oversampling. Inner stopping uses grouped raw intake signatures and log loss; preprocessing is fitted after the inner split, then refitted with fresh weights on all permitted training data for the selected epoch count.
- **Controls and combinations:** a linear reason-SVD control, a three-reason XGBoost control, and three fixed XGBoost/neural probability means. Six base configurations and nine policies are evaluated in each history regime.

## Controlled temporal comparison

| Regime | Initial model training | Selection | Final refit | Evaluation |
|---|---|---|---|---|
| Recent history | 2019-2020: 18,681 visits | 2021: 8,939 | 2019-2021: 27,620 | 2022: 8,411 |
| Expanded history | 2015-2020: 62,798 visits | Same 2021 visits | 2015-2021: 71,737 | Same 2022 visits |

Candidate settings are fixed before fitting. Each regime chooses the highest 2021 exact accuracy, with macro-F1 and immediate/emergent recall breaking ties. Both selection records are saved before any 2022 predictions are scored. Every fixed candidate is then refitted on its past years. All eligible 2022 records remain in the denominator, including missing vitals. The 2022 cohort was inspected in earlier project experiments, so this is exploratory temporal reuse, not a fresh independent test. Stable patient IDs and cross-year hospital identity are unavailable. Exact past/input matches are audited rather than treated as proof of repeat patients or removed from evaluation.

Recent-history selected policy: `two_xgb_neural_mean`. Expanded-history selected policy: `deep_xgb_neural_mean`.

| Fixed policy | Recent-history accuracy | Expanded-history accuracy | Expanded macro-F1 | Expanded immediate/emergent recall |
|---|---:|---:|---:|---:|
| Depth-5 XGBoost + neural (expanded selected) | 61.24% | 61.32% | 0.3519 | 19.50% |
| XGBoost depth 5, five reasons | 60.91% | 61.30% | 0.3851 | 21.99% |
| Two XGBoost models + neural | 61.04% | 61.27% | 0.3560 | 18.80% |
| Depth-3 XGBoost + neural | 60.65% | 60.83% | 0.3304 | 17.46% |
| XGBoost depth 3, five reasons | 60.40% | 60.72% | 0.3639 | 18.80% |
| ReLU neural + reason SVD | 61.07% | 60.72% | 0.3149 | 18.16% |
| XGBoost depth 3, three reasons | 60.18% | 60.58% | 0.3617 | 18.73% |
| Weighted tanh neural + reason SVD | 58.14% | 59.27% | 0.4005 | 39.58% |
| Linear + reason SVD | 58.91% | 59.10% | 0.2797 | 12.66% |

Always predicting the training majority category (3) scores 54.83% on 2022. The expanded selected model got **5,158/8,411** correct; 95% would require at least **7,991/8,411** correct.

Comparing the separately selected procedures gives a **+0.29 percentage-point** change. The descriptive paired masked-hospital bootstrap interval is **-0.32 to +0.92 points**. Holding the expanded selected policy fixed in both histories changes its correct total by **7** (+0.08 points). Adding earlier years changes both sample size and historical case mix, so this is not a pure causal estimate of sample-size benefit. The uncertainty calculation is descriptive and not a survey-design-based national inference.

## Detection by native urgency category

| Expanded selected model: actual category | Support | Precision | Exact-category recall | F1 |
|---|---:|---:|---:|---:|
| 1: Immediate | 130 | 100.00% | 10.77% | 0.1944 |
| 2: Emergent | 1,434 | 59.28% | 18.48% | 0.2818 |
| 3: Urgent | 4,612 | 63.29% | 83.56% | 0.7203 |
| 4: Semi-urgent | 2,014 | 55.10% | 50.70% | 0.5281 |
| 5: Nonurgent | 221 | 50.00% | 1.81% | 0.0349 |

Immediate/emergent recall counts native categories 1/2 as detected when either 1 or 2 is predicted. The expanded selected model detects only 19.50% of these visits. Its less-urgent prediction rate is 22.67%. Most correct predictions come from common categories. The accuracy improvement does not compensate for weak high-acuity detection; these results do not support clinical deployment.

## Did the added fields help?

With the same expanded history and depth-3 XGBoost configuration, five reasons score 60.72% versus 60.58% using the first three. This is a matched feature ablation, reported after the pre-test model choice; it does not justify reselecting a model on 2022.

| Regime / neural model | Architecture | Selected epochs |
|---|---|---:|
| recent_2019_2021 / ReLU neural + reason SVD | 47 -> 64 -> 32 -> 5 | 20 |
| recent_2019_2021 / Weighted tanh neural + reason SVD | 47 -> 64 -> 32 -> 5 | 19 |
| expanded_2015_2021 / ReLU neural + reason SVD | 47 -> 64 -> 32 -> 5 | 26 |
| expanded_2015_2021 / Weighted tanh neural + reason SVD | 47 -> 64 -> 32 -> 5 | 25 |

![Expanded-data comparison](figures/nhamcs_expanded.png)

## Other larger sources searched

- [Gu et al., 2026](https://doi.org/10.1186/s12873-026-01489-9) describes 113,302 cleaned triage entries; data are available from the corresponding author upon reasonable request, without a public download established here.
- [Hinson et al., 2018](https://doi.org/10.1186/s12245-017-0161-8) describes 96,071 Brazilian encounters; a limited deidentified dataset requires written request and participating institutional review-board approval. Its reference score also uses retrospective encounter knowledge.
- [Malaysian multimodal study, 2026](https://arxiv.org/abs/2607.16662) describes 11,102 triage records; a public patient-level release was not established from the available paper links. No records were acquired.
- Full MIMIC-IV-ED remains a strong feature-matched candidate with credentialing, training and a data-use agreement. The open demo is too small for the requested larger-data experiment. No controlled-access mirror or synthetic substitute was used.

## Files, checks and reproduction

- `backend/ml/data/prepare_nhamcs_expanded.py`: eight-year official importer with five reasons and native target provenance; earlier four-year importer remains intact.
- `backend/ml/training/nhamcs_expanded_models.py`: strict source schema, reason hashing/SVD, native-missing-value trees, neural models and probability fusion.
- `backend/ml/training/nhamcs_expanded_benchmark.py`: matched temporal histories, pre-2022 selection, candidate/weighted scores, cluster intervals, persisted models and serving-hash checks.
- `backend/ml/evaluation/report_nhamcs_expanded.py`: aggregate report, paired comparisons and plot.
- `backend/tests/test_nhamcs_expanded.py`: 17 import, zero/missing, reason encoding, train-only preprocessing, temporal isolation, ablation and checkpoint checks.
- `output/datasets/nhamcs_expanded/`: local original releases and normalized data; `output/datasets/nhamcs_expanded_models/`: local research models, predictions, protocols and results. Both remain ignored by git.

From `backend/` using the optional `ml/training/requirements-boosting.txt` research environment:

```powershell
python -u -B -m ml.data.prepare_nhamcs_expanded
python -u -B -m ml.training.nhamcs_expanded_benchmark --package-dir ../output/dataset_readers
python -B -m ml.evaluation.report_nhamcs_expanded --results ../output/datasets/nhamcs_expanded_models/results.json --data ../output/datasets/nhamcs_expanded/native_intake.csv --docs-dir ../docs
```

Use a fresh benchmark output directory on repeat runs. `--package-dir` is only needed for the workspace-local optional libraries. Both selected checkpoints reproduced all evaluation probabilities after reload. All models have native research schemas and are excluded from the KTAS serving loader. RAKSHA's active model, clinical workflow rules and intake form were unchanged. Aggregate machine-readable results and audit: `NHAMCS_EXPANDED_RESULTS.json`, `NHAMCS_EXPANDED_IMPORT_PROFILE.json`, `NHAMCS_EXPANDED_VERIFICATION.json`.
