# Dataset search and implemented changes

The latest [best-dataset decision review](BEST_DATASET_RECOMMENDATION.md) compares the full project requirements and access routes, with new NEDIS, MC-MED, PECARN and Indian sources. It identifies the best option for the existing expert-KTAS target separately from larger native ESI and community-referral research. It includes audited public PECARN/TITCO metadata and does not claim a new training result.

Latest follow-up: [new dataset search, 10 November 2026](NEW_DATASET_SEARCH_2026_11_10.md) verifies a previously unused public pediatric Manchester dataset with **60,735 rows**, plus a downloaded UPMC trauma-transfer source and three additional candidate listings. The Manchester source is suitable for separate native pediatric research, with important scope, missingness and protocol-shortcut limitations; it is not an adult expert-KTAS expansion. No model was fitted in that search.

Follow-up requested by the user: [another dataset search and completed neural-transfer experiment](EXTERNAL_DATASET_RETRY_REPORT.md). The Iranian dataset was subsequently acquired and trained separately; the results below describe the initial search.

Reviewed 3 November 2026. The strongest large source reviewed for RAKSHA's intake features is **MIMIC-IV-ED**, conditional on authorized access and a separate ESI research task. I found no larger, directly downloadable source in this search that matches both the current intake fields and the current expert-KTAS target. The current expert-KTAS model remains active.

## Sources and decisions

| Source | Records and labels | Suitability and action |
|---|---|---|
| [Moon et al. 2019](https://journals.plos.org/plosone/article?id=10.1371/journal.pone.0216972) | 1,267, expert KTAS | Existing supervised source. Audited hospital-dependent missingness and ran controlled input-policy experiments. |
| [Lee et al. 2019](https://journals.plos.org/plosone/article?id=10.1371/journal.pone.0216519), [author's Figshare release](https://doi.org/10.6084/m9.figshare.8044793) | 16,716 released rows, routine KTAS | Downloaded and profiled. Missing core vitals, pain rating, mental status and complaint text; selected pain-reporting population. Unsuitable for pooling into the current expert-label model. CC BY 4.0. |
| [MIMIC-IV-ED 2.2](https://physionet.org/content/mimic-iv-ed/2.2/) | About 425,000 ED stays, nurse ESI | Best feature fit reviewed: intake vitals, BP, pain and complaint text; age from linked core patients. Full access requires PhysioNet credentialing, training and a signed DUA. Separate ESI adapter implemented; full data not downloaded. |
| [Official ED demo](https://physionet.org/content/mimic-iv-ed-demo/2.2/) plus [core demo](https://physionet.org/content/mimic-iv-demo/2.2/) | Official 100-patient core cohort; actual ED files: 222 visits from 64 patients | Downloaded official files and ODbL 1.0 licenses. Validated import produces 207 labelled adult encounters from 56 patients. A schema/quality fixture, not a clinical accuracy benchmark. |
| [Song et al. 2026](https://pmc.ncbi.nlm.nih.gov/articles/PMC13025175/) | 133,198, initial clinician KTAS | Potential future collaboration. Patient data are not publicly released; access is subject to institutional and IRB review. No expert adjudication guarantee. |
| [MIETIC](https://physionet.org/content/mietic/1.0.0/) | 9,629, ESI instruction cases | Credentialed, MIMIC-derived and partly generated presentations. Not an independent KTAS expansion; not selected. |

Full source URLs, licences, file hashes and feature compatibility decisions are recorded in [dataset_catalog.json](../backend/ml/data/dataset_catalog.json). The [WHO emergency-care dataset](https://www.who.int/publications/m/item/who-dataset-for-emergency-care) is a useful collection dictionary, rather than patient records for training.

## Why the open KTAS expansion was not merged

The downloaded Lee workbook has 16,716 rows and 15 columns. Its detailed paper results agree with that count, although the abstract differs. Local label counts are 167 / 2,509 / 8,776 / 4,217 / 1,047 for KTAS 1–5.

It contains age, sex, complaint category and arrival mode, but **no SpO2, RR, temperature, heart rate, BP, pain score, AVPU mental status or free-text chief complaint**. Its `Group` field describes whether pain was used as a KTAS modifier; it does not mean pain present versus absent. The study excludes people without pain complaints and with unclear consciousness. Outcomes such as hospitalization and ICU admission are later events and cannot substitute for missing intake predictors. These limitations prevent treating 16,716 extra rows as an automatic improvement to the expert-labelled model.

Downloaded originals are under `output/datasets/ktas_lee2019/`; their metadata and checksums are retained in [LEE2019_DATA_PROFILE.json](LEE2019_DATA_PROFILE.json). The original 1,267-row KTAS training CSV has not been altered.

## Missingness audit and measured results

SpO2 is missing for **100% of hospital 1's 688 records**, versus **1.55% of hospital 2's 579 records**. Urgent levels 1–2 occur in 12.50% versus 27.63% of their records. This creates a plausible hospital shortcut through measurement availability; the association alone does not prove what the model learned.

I predeclared three policies and compared the same three model configurations for each: logistic regression C=10, balanced logistic regression C=1, and the partially resampled neural network. Each policy uses the same 3 outer grouped folds and 3 inner folds. Hyperparameters are selected only on each training partition. Identical full-intake signatures stay together. Hospital transfer selects models using only the other hospital. Stable patient IDs are unavailable in the original release, so this is only partial protection against patient overlap.

| Policy | Reused development accuracy | Nested accuracy | Nested macro-F1 | Nested urgent recall (1/2) | Nested undertriage |
|---|---:|---:|---:|---:|---:|
| All current inputs + numeric missing flags | 69.29% | **63.85%** | **0.5703** | 60.57% | **19.42%** |
| Exclude SpO2 from model predictors | **70.87%** | 62.27% | 0.5618 | **67.07%** | 20.84% |
| Keep inputs, remove numeric missing flags | 68.50% | 61.40% | 0.5278 | 66.26% | 20.44% |

| Policy | Held-out hospital 1 accuracy / urgent recall | Held-out hospital 2 accuracy / urgent recall |
|---|---:|---:|
| All current inputs | 45.20% / 20.93% | 54.40% / 61.88% |
| Exclude SpO2 | 54.07% / 46.51% | 54.40% / 61.88% |
| Remove numeric missing flags | 54.07% / 38.37% | 51.64% / 72.50% |

![Exploratory validation and hospital-transfer trade-offs](figures/dataset_robustness.png)

These are exploratory comparisons on previously inspected data, without an independent new test cohort or a statistical claim of improvement. Removing SpO2 helps one transfer direction and urgent recall, but reduces pooled nested accuracy and increases overall undertriage. Removing flags cannot eliminate missingness information from imputed values. **No candidate replaces the active model on this evidence.** SpO2 remains a recorded field and feeds the independent clinical workflow rules.

Exact fold results, source rows, predictions, configurations and class metrics are in [DATASET_ROBUSTNESS_RESULTS.json](DATASET_ROBUSTNESS_RESULTS.json).

## Implemented ESI import route

`backend/ml/data/prepare_mimic_ed.py` reads only the official `triage`, `edstays` and core `patients` tables:

1. Joins encounters by **subject_id and stay_id**, then joins age metadata by subject_id. Duplicate or mismatched keys stop import.
2. Computes approximate visit age from anchor age and year difference; flags source ages topcoded to 91. Retains pseudonymous patient groups for future patient-separated evaluation.
3. Converts documented Fahrenheit temperatures to Celsius. Possible Celsius entries inside the Fahrenheit column become missing with a flag; their units are not guessed. [Official triage documentation](https://mimic.mit.edu/docs/iv/modules/ed/triage.html), [age documentation](https://mimic.mit.edu/docs/iv/modules/hosp/patients.html).
4. Preserves missing values and measured pain zero. Unparsed pain strings and values outside supported intake ranges become missing with quality counts. No clipping to normal values or invented mental-status/injury fields.
5. Exports the unchanged native **esi_acuity** target with **esi-research-v1** provenance. Never renames ESI to expert KTAS, trains or deploys a model.
6. Excludes later vitals, disposition, death, treatments and discharge diagnoses through an intake allowlist.

Official demo validation: 222 input visits; 15 missing acuity labels excluded; **207 retained visits from 56 patients**, with class counts ESI 1=18, 2=97, 3=90, 4=2, **5=0**. Quality checks flag one possible Celsius temperature, one unsupported diastolic BP and 19 unparsed/unsupported pain entries. Ten retained encounters have topcoded age metadata. See [MIMIC_DEMO_IMPORT_PROFILE.json](MIMIC_DEMO_IMPORT_PROFILE.json) for exact hashes and counts.

The KTAS data loader now explicitly rejects `esi_acuity` data. The serving artifact loader verifies that the declared target is `ktas_expert`, even when class numbers and schema strings otherwise match. These checks prevent accidental scale mixing.

## Changed project files

| File | Purpose |
|---|---|
| `backend/ml/data/dataset_catalog.json` | Reviewed datasets, access, feature/label compatibility, hashes and decisions. |
| `backend/ml/data/prepare_mimic_ed.py` | Separate MIMIC ESI importer with identity, unit, age and leakage checks. |
| `backend/ml/data/ktas.py` | Reject incompatible ESI-target records from KTAS training/evaluation. |
| `backend/ml/preprocessing/pipeline.py` | Optional numeric missing-indicator policy for controlled experiments. |
| `backend/ml/training/neural_network.py` | Apply the same policy inside neural early-stopping and refit preprocessing; retain compatibility with existing fitted artifacts. |
| `backend/ml/training/experiments.py` | Artifact helper can record the exact predictor subset. Existing training defaults remain the same. |
| `backend/ml/training/dataset_robustness.py` | Reproducible grouped nested and hospital-transfer audit; writes results without replacing artifacts. |
| `backend/ml/inference/loader.py` | Verify native target and expose input-policy metadata. |
| `backend/ml/evaluation/plot_dataset_audit.py` | Reproduce the comparison figure from stored results. |
| `backend/tests/test_dataset_sources.py`, `backend/tests/test_ml.py` | Unit conversion, missing values, age joins, grouping, outcome exclusion, invalid-key rejection and label-scale isolation. |
| `.gitignore` | Keep original/derived external datasets and a private-data directory out of Git. |

No UI field changes are needed for these imports: RAKSHA already collects the available intake measurements. No new patient fields are inferred from external people. The research pipeline and native KTAS service remain distinct from rule-based workflow risk.

## Reproduce locally

Run from `backend` after installing its requirements. The downloaded official demo files are local in `output/datasets/mimic_ed_demo_2_2/` at the repository root:

```powershell
python -m ml.data.prepare_mimic_ed --triage ../output/datasets/mimic_ed_demo_2_2/triage.csv.gz --edstays ../output/datasets/mimic_ed_demo_2_2/edstays.csv.gz --patients ../output/datasets/mimic_ed_demo_2_2/patients.csv.gz --output ../output/datasets/mimic_ed_demo_2_2/esi_research.csv
python -m ml.training.dataset_robustness
python -m ml.evaluation.plot_dataset_audit
python -m pytest -q
```

The figure command needs optional `matplotlib`. The three official source URLs, byte hashes and downloaded licenses are retained in `output/datasets/mimic_ed_demo_2_2/download_manifest.json` and the tracked import profile. All external data files stay local and are ignored by Git; licences continue to apply to any later redistribution.

For full MIMIC-IV-ED, obtain authorized ED and core files through PhysioNet. The same adapter supports `--dataset-kind credentialed --authorization-note "<documented local access basis>"` and separate output under `private_datasets/`. The next modelling step would require a **separate patient-grouped ESI model/task**, or expert KTAS relabelling of an approved subset. It cannot be claimed as KTAS improvement merely by adding ESI rows. If KTAS remains the required output, obtaining reviewed KTAS records with complete intake fields is the more direct expansion route.

Validation for this change: **105 backend tests passed**, including the new source-isolation and missingness-policy tests. Both existing trained artifacts loaded and predicted successfully in a fresh Python process; checksums are in [DATASET_ARTIFACT_VERIFICATION.json](DATASET_ARTIFACT_VERIFICATION.json). The model files and live deployment are not replaced by this audit.
