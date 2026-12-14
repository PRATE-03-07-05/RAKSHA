# Additional dataset search, 10 November 2026

Subsequent broader review: [Best dataset options for RAKSHA](BEST_DATASET_RECOMMENDATION.md) compares the current expert-KTAS task with large adult ESI, pediatric and Indian referral routes. It adds NEDIS, MC-MED, PECARN, TITCO-I and other verified access leads; the Manchester findings below remain a separate pediatric-source audit.

The strongest new downloadable triage source found in this search is **Seiger et al.'s pediatric Manchester Triage System (MTS) dataset**. I downloaded its original workbook and verified **60,735 rows, 13 columns and all five native urgency classes**. It is a useful candidate for a **separate pediatric MTS research model**, rather than additional labels for the current adult expert-KTAS model. This search did not train or replace a model, and establishes no new prediction accuracy.

## Verified Manchester source

- Authors: Nienke Seiger, Mirjam van Veen, Helena Almeida and colleagues (2014), [PLOS ONE paper](https://doi.org/10.1371/journal.pone.0083267).
- Original [Data S1 workbook](https://doi.org/10.1371/journal.pone.0083267.s002), also distributed by [PLOS on Figshare](https://api.figshare.com/v2/articles/901859). Current Figshare metadata specifies **CC BY 4.0**; retain author/source attribution.
- Four pediatric EDs in the Netherlands, Portugal and United Kingdom, collected during 2006–2010. The paper describes children under 16; the release contains 22 missing ages and six ages exactly 16. It does not supply a general adult population.
- The abstract reports 60,375, but the detailed results and downloaded workbook both contain **60,735**. Use the verified release count.

The local original is `output/datasets/seiger_2014_mts/Data_S1.xls` (10,487,808 bytes), with SHA256 `320dfc67436d0431acf9f7869bfdb7ab5b079ee432931a9d39b37319b76cf86c`. Its MD5 agrees with the publisher's Figshare metadata. [MTS_DATASET_PROFILE.json](MTS_DATASET_PROFILE.json) records aggregate checks, source links, class counts and missingness by hospital. Original rows have not been altered or imputed.

| Released field | Possible role in a separate model |
|---|---|
| Age | Pediatric age in years, including infants |
| Respiratory rate, heart rate, temperature, oxygen saturation | Four measured vital signs; preserve missingness and review zero values |
| Presenting problem | Native complaint category with 11 observed categories; not free-text chief complaint |
| Original MTS | Original five-level routine nurse triage target |
| MTS 1 | Separate retrospectively modified triage target; exclude as a predictor |
| Positive discriminator | Selected Manchester decision element; exclude from the primary intake prediction experiment |
| Hospitalisation | Later outcome; exclude as a triage predictor |
| Patientnumber, Hospital, Arrival date | Release metadata for auditing and evaluation, not primary predictors |

The original classes are Emergent **779**, Very urgent **9,623**, Urgent **14,151**, Standard **35,908**, Non urgent **274**. Their names and meanings remain native MTS. There is no numerical MTS-to-expert-KTAS conversion.

Missingness is material: respiratory rate **61.29%**, heart rate **47.79%**, temperature **47.77%**, oxygen saturation **53.79%**. Only **17,643** rows record age plus all four vital signs; **23,674** have all four vital signs missing. Fernando Fonseca has no respiratory-rate measurements in its 11,405 rows. No BP, pain rating, structured mental status, dedicated binary injury field or free-text chief complaint is released. Observed zeros and age boundaries need a documented handling policy before training.

The 60,735 unique `Patientnumber` values are consecutive release row keys. They do not establish stable patient identity across visits. Patient-independent evaluation cannot be claimed from this identifier alone.

## Why a high reported score needs care

The [original paper](https://doi.org/10.1371/journal.pone.0083267) explains that the selected positive discriminator determines the Manchester urgency category. A descriptive lookup using each discriminator's most common label **within this same release** matches 60,104 of 60,735 labels (98.96%). This is an audit of how the protocol is recorded, **not a trained model result or held-out accuracy**. RAKSHA does not currently collect a reviewed Manchester discriminator.

A [2026 study using this dataset](https://doi.org/10.1007/s11042-026-21736-2) reports up to 99% accuracy, but merges five classes into three and includes triage decision information. That result cannot demonstrate 95% accuracy on our current five-class expert-KTAS task.

For a useful subsequent experiment, keep all five **Original MTS** classes and start with age, the four vitals and native presenting-problem category. Exclude the other label, selected discriminator, hospitalization, row keys, site and arrival date from the primary predictors. Fit imputation and all other preprocessing within training partitions. Compare a modest neural model with linear and boosting baselines. Use hospital-held-out evaluation as well as a prespecified uninspected evaluation partition, and report class recall, high-acuity misses, macro-F1 and calibration alongside accuracy. This would measure pediatric protocol prediction; it would still require separate evidence before use in RAKSHA's clinical workflow.

## Other newly located sources

| Source | Evidence and decision |
|---|---|
| [UPMC trauma transfer, Kulkarni et al. 2019](https://doi.org/10.6084/m9.figshare.7359527.v1), [paper](https://doi.org/10.1371/journal.pone.0212201) | Downloaded CC BY 4.0 CSV: **2,592 rows, 182 columns**. It concerns trauma-center transfer, not five-level urgency. It has repeated study IDs, differing transfer columns and retrospective diagnosis/injury fields. Possible future referral research after codebook review; not a KTAS training expansion. |
| [Edendale trauma/SATS register](https://data.mendeley.com/datasets/p96frd99xb/1) | Public CC BY 4.0 listing describes April 2018/2019/2020 trauma presentations with injury mechanism and SATS scores. File retrieval returned 403 in this environment; row count, exact fields and vitals are unverified. Narrow trauma candidate, not yet acquired. |
| [Multinational NEWS cohort](https://datadryad.org/dataset/doi:10.5061/dryad.d22q6vh) | Public CC0 metadata describes **1,303** adults and a listed XLS file, with 30-day mortality/ICU outcomes. File endpoints returned 401/403; actual file fields and rows remain unverified. A separate risk-prediction task. The documented 54 deaths imply 95.86% survival-majority accuracy, illustrating why this target would not satisfy the triage goal. |
| [COVID patient triage](https://data.mendeley.com/datasets/9y28sc29f6/1) | CC BY 4.0 listing describes **580** labelled medical records. Files could not be retrieved; label meanings and fields remain unverified. Small and disease-specific, so not prioritized. |

The UPMC paper's **235,605** screened injured encounters and **3,199** analyzed patients are not the released CSV row count. The local file has only 1,779 distinct nonmissing study IDs and 32 missing ages. `transfer` and `codedtransfer` have different distributions, so their meanings cannot be assumed interchangeable. Full aggregate checks are in [UPMC_TRAUMA_DATASET_PROFILE.json](UPMC_TRAUMA_DATASET_PROFILE.json). No later diagnoses, severity scores or outcomes were approved for intake prediction.

## Project changes and verification

- `backend/ml/data/review_mts.py`: checksum-pinned acquisition and aggregate audit of the original workbook. It writes a review profile; it does not export training rows or invoke fitting.
- `backend/ml/data/requirements-readers.txt`: adds optional research-only `xlrd==2.0.2` for the original XLS format. No serving dependency changed.
- `backend/ml/data/dataset_catalog.json`: records five new sources, verified counts/access and compatibility decisions.
- This report, the two aggregate profiles, and links in the data README, ML documentation and original search report document the findings.
- Downloaded originals remain under ignored `output/datasets/`; no patient rows are added to the source repository. No form, API, database or workflow fields changed.

Reproduce from the repository root:

```powershell
python -m pip install --target output/dataset_readers --no-deps xlrd==2.0.2
```

Then from `backend/`:

```powershell
python -m ml.data.review_mts --reader-dir ../output/dataset_readers
```

The original workbook's SHA256 and publisher MD5 were verified, the complete audit command ran successfully, and the aggregate profile agrees with independently inspected worksheet counts. Both active model hashes still match their prior values (`ea4762c8…` and `e814a2d9…`). The 95% expert-KTAS goal remains unmet; finding this dataset does not establish a model improvement.
