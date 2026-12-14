# Free datasets for RAKSHA: expanded search and verified download

**Training follow-up, 11 November:** [Completed Lampang benchmark](LAMPANG_BENCHMARK_REPORT.md). The selected native-ESI ensemble scored 80.51% exact held-out accuracy; best neural network 79.00%. The 95% target was not reached. The search-only statements below describe the earlier acquisition turn.

Reviewed 10 November 2026 after the NEDIS download attempt. This review distinguishes **free and directly downloadable** from **free but requiring credentials/approval**. It extends the existing 30-entry catalogue; it is not a claim to have searched every dataset worldwide.

**Best newly found immediate experiment: Lampang Hospital's open ESI dataset.** Its original workbook was downloaded and audited: 45,245 visits, including 42,474 records for patients aged 16 or above. It has much better coverage of the current intake measurements than several previously tested open sources. This is a recommendation for a separate native-ESI research experiment, not evidence of improved expert-KTAS accuracy.

**Best exact-target open source remains Moon's 1,267 expert-KTAS records. Best large no-cost option with an access process remains MIMIC-IV-ED.** No new source establishes 95% exact five-class accuracy for RAKSHA.

## Search scope and selection criteria

The search covered original Figshare, Mendeley Data, Zenodo, Dryad, PhysioNet, UCI/OpenML, Kaggle and Hugging Face listings, linked research papers, and Indian/South Asian/African institutional sources. Parallel searches focused on general ED acuity, LMIC/community/referral workflows, and provenance/access verification. Existing sources and mirrors were checked against the local catalogue rather than counted as new cohorts.

Candidates were assessed for real clinical provenance, intake measurements, original urgency labels, age/setting, class coverage, missingness, repeat-patient/time/site identifiers, licence, download availability and applicability to RAKSHA. Research papers, dictionaries, aggregate tables, simulated rows and repackaged MIMIC/Yale/Moon records do not constitute newly acquired independent clinical training records.

## Practical shortlist

| Dataset | Size and access | Fit and decision |
|---|---|---|
| [Lampang Hospital](https://doi.org/10.6084/m9.figshare.26232080.v1) | **45,245 verified records**, direct download, CC BY 4.0 | **Best new immediate experiment.** Routine ESI, six vitals, age, pain, GCS and coded complaint; mixed ages, single site and no patient/date identifiers. |
| [Moon expert KTAS](https://doi.org/10.1371/journal.pone.0216972) | 1,267 records already held, CC BY 4.0 | Best match to current expert-KTAS target; small and repeatedly used in previous experiments. |
| [MIMIC-IV-ED 2.2](https://physionet.org/content/mimic-iv-ed/2.2/) | 425,087 documented ED stays; no-cost credentialed research access | Strongest large feature-matched development source reviewed. Initial vitals, pain, complaint text; age requires linked core data. Separate ESI target. |
| [Yale ED](https://github.com/yaleemmlc/admissionprediction) | 560,486 released visits already acquired | Largest previously acquired general ED source; tested already. Measurement timing and unclear separate data licence limit its ranking. |
| [CDC NHAMCS](https://www.cdc.gov/nchs/nhamcs/documentation/index.html) | 80,148 eligible visits in our 2015–2022 import | Clear official public-use route; already tested. Native CDC urgency and coded reasons, not expert KTAS. |
| [Seiger pediatric MTS](https://doi.org/10.1371/journal.pone.0083267.s002) | 60,735 verified rows already held, CC BY 4.0 | Useful separate pediatric task; substantial missing vitals and a triage-selected discriminator. |
| [TITCO-I, India](https://github.com/titco/titco-I) | 16,000 documented patients, public CSVs, CC BY 4.0 plus source policy | Indian trauma auxiliary research; lacks the current general five-level target. Metadata acquired previously. |

The sizes above are not interchangeable: some are downloaded row counts, others are published totals or eligible imported subsets. Prior model results are recorded in the existing experiment reports; this search did not retrain those models.

## Lampang: what was actually downloaded

- Original release: [Figshare version 1](https://doi.org/10.6084/m9.figshare.26232080.v1), Noppadon Seesuwan, published 5 August 2024.
- Direct file: [DatasetPredictTriage.xlsx](https://ndownloader.figshare.com/files/47540435).
- Local file: `output/datasets/lampang_triage_2024/DatasetPredictTriage.xlsx`.
- Size: **4,050,395 bytes**. SHA-256: `eb5181a745e426cb28019824022565dc259115b691f20d7f82ffb45cfca82f4d`.
- Licence: **CC BY 4.0**. Preserve attribution and identify modifications.
- Saved evidence: original repository metadata, download manifest and [aggregate profile](LAMPANG_DATASET_PROFILE.json).

The [primary preprint](https://www.preprints.org/manuscript/202408.0428/v1) describes nurse-assigned ESI at Lampang Hospital, non-traumatic visits, and complete-case selection from 72,389 records. Its methods give 2023–2024 as the collection period. The repository description instead says 2026–2027 despite its 2024 publication; this inconsistency is retained in the audit. The workbook's 45,245 rows match the paper's results, while the repository description and PDF abstract say 45,246. The study is a preprint, not peer-reviewed. Its reported 81% gradient-boosting accuracy is an author result, **not a RAKSHA result**.

### Verified class coverage

| Native ESI | All ages | Age 16+ |
|---|---:|---:|
| 1 | 4,784 | 4,688 |
| 2 | 25,200 | 23,540 |
| 3 | 10,739 | 10,200 |
| 4 | 3,593 | 3,213 |
| 5 | 929 | 833 |
| Total | **45,245** | **42,474** |

There are 41,638 records aged 18+. The full age range is 0–105. These age counts are preliminary cohort counts before any future quality exclusions or duplicate handling.

### Fit to current RAKSHA fields

| RAKSHA field | Released column | Compatibility |
|---|---|---|
| Age | `age` | Present; choose the age cohort explicitly. |
| SpO2 | `spo2` | Present. |
| Respiratory rate | `rr` | Present. |
| Temperature | `temp` | Present; source values are Celsius-like, units require explicit importer documentation. |
| Heart rate | `pr` | Present as pulse rate. |
| Systolic / diastolic BP | `bp_sys` / `bp_di` | Both present. |
| Pain score | `pain scale` | Values 0–10 occur; formal recording semantics still need review. |
| Mental status | `gcs_sum` | GCS is present, **not AVPU**; do not rename or automatically map it. |
| Chief complaint | `cbd` | Coded complaint categories, **not free text**. |
| Injury | None | No dedicated field; do not manufacture individual values from the cohort description. |

Thus eight current inputs have directly corresponding columns, with unit/semantic review still necessary. The other three are missing or have a different representation. Additional columns include sex, arrival context, mean arterial pressure and shift.

No released cells were empty, consistent with complete-case selection; this does not prove absence of undocumented missing-value codes or selection bias. Checks found two zero pulse rates, six rows with systolic below diastolic BP, and one exact duplicate after excluding the row index. All released SpO2, GCS and pain values were within their broad numeric scales. Patient identifiers, encounter dates and site variation are unavailable, so patient-independent, temporal or external validation cannot be established from this workbook alone.

The source also contains `ett` and `tt`, whose meanings and measurement timing were not established. Exclude them pending review. `order` is a row index, never a clinical predictor. `triagelevel` is the target, never an input. Preserve unusual values for audit; do not silently replace them with normal measurements.

## Other new leads and why they ranked lower

| Candidate | Evidence and disposition |
|---|---|
| [Frere Hospital, South Africa](https://datadryad.org/dataset/doi:10.5061/dryad.76854) | Open CC0 release lists a 201 KB Stata file with vitals and complaints; paper includes SATS. Official file retrieval returned HTTP 403, so released row count/schema remain unverified. Clinically stable, conscious adult selection and trauma predominance limit relevance. |
| [CARDIO-ML](https://data.mendeley.com/datasets/zfszfmpb82/1) | 574 documented patients, CC BY 4.0, external Drive folder. ECG-focused and small; actual acuity-label scale, intake schema and file availability were not verified. Not downloaded. |
| [HAI latest release](https://zenodo.org/records/23641403) | Existing catalogue lead refreshed: 119,743 documented admissions. Admitted-patient/first-day selection, unspecified triage scale, severe RR missingness and noncommercial data terms prevent prioritizing it over Lampang. No new patient files acquired. |
| [eICU open demo](https://physionet.org/content/eicu-crd-demo/2.0.1/) | More than 2,500 ICU stays, open ODbL. Real physiological data, but no suitable general ED triage target. |
| [ER-REASON 1.1.0](https://physionet.org/content/er-reason/1.1.0/) | 3,984 documented encounters, UCSF. Credentialed with additional project review; clinical notes can include later information. Smaller and less immediately usable than MIMIC for this task. |
| [KEMU Punjab Telemedicine](https://kemu.edu.pk/research-data-repository/) | Official ZIP accessible, but headers lack vitals and urgency labels and include names/record identifiers. Not retained or used. |
| [Smart Triage Jinja](https://borealisdata.ca/dataset.xhtml?persistentId=doi:10.5683/SP3/MSTH98) / [Kenya](https://journals.plos.org/digitalhealth/article?id=10.1371/journal.pdig.0000293) | Pediatric admission-risk cohorts, application/approval requirements; not unrestricted adult triage downloads. |
| [Uganda IITT](https://pmc.ncbi.nlm.nih.gov/articles/PMC12495705/) | Relevant outpatient workflow but small, request-only and three-tier target. |

### False shortcuts screened out

- [FedMML ED Triage](https://huggingface.co/datasets/olaflaitinen/fedmml-ed-triage/blob/main/README.md): 87,234 **synthetic** rows, with vitals generated conditional on ESI. Cannot demonstrate clinical generalization.
- [AI Emergency Medicine Turkiye](https://www.kaggle.com/competitions/ai-emergency-medicine-turkiye): one million simulated encounters; not one million independently observed patients.
- [Yale Hugging Face copy](https://huggingface.co/datasets/kondratevakate/hospital-triage-and-patient-history-data): repackaging of data already tested, not a new source.
- [Foundational triage study](https://pmc.ncbi.nlm.nih.gov/articles/PMC12314101/): the public workbook is MIMIC-derived; Chinese institutional cohorts remain request-only. A supplementary file is not an independent unrestricted cohort or a substitute for original access conditions.
- [Mendeley triage scenarios](https://data.mendeley.com/datasets/dd359z6trk/2), [RepVig](https://zenodo.org/records/12805049) and [simulated emergency services](https://zenodo.org/records/14270002): vignette/simulation or different-task data.
- [Western Cape dispatch study](https://pmc.ncbi.nlm.nih.gov/articles/PMC11887241/): large published response count, but available PDF/DOCX supplements do not establish a downloadable patient-level training table.

## Free MIMIC access clarification

The [official PhysioNet FAQ](https://physionet.org/about/faqs/) says the required CITI course is free through its documented **Massachusetts Institute of Technology Affiliates → Data or Specimens Only Research** route, including researchers at other institutions. Credentials, training verification and the data-use agreement are still required; ordinary approval typically takes one to two weeks. No paid course or cloud service is necessary for the standard download route. These conditions distinguish no monetary cost from immediate anonymous access.

## Recommended next experiment

1. Keep the current expert-KTAS model and its recorded evaluation history intact.
2. Build a separate Lampang **native ESI** research import, initially using reviewed age/vitals/pain. Add GCS and categorical CBD only as explicit source-native features; do not force them into AVPU or free-text fields.
3. Define the population, quality rules and predictor set before modelling. Exclude row index, target and unclear procedure fields. Keep identical predictor records in the same partition; this helps duplicate control but cannot substitute for missing patient identifiers.
4. Fix a development/evaluation split and compare a majority baseline, regularized tabular model, gradient boosting and a neural network. Select on development data only; report class recall, macro-F1 and urgent-case undertriage alongside exact accuracy. Do not tune repeatedly to the evaluation partition.
5. Evaluate any useful approach separately against expert-KTAS data and later an independently labelled Indian cohort. Native ESI accuracy does not establish KTAS or community-referral performance.

This turn completed search, acquisition and aggregate auditing. **No new model was trained, no new accuracy was measured, and no model or clinical application fields were replaced.** The changed project material is documentation/catalogue metadata and the ignored download folder. File size, repository checksum, workbook integrity, row/class counts and unchanged active model/data hashes are recorded in `FREE_DATASET_SEARCH_VERIFICATION.json`.
