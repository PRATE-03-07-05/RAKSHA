# Best dataset options for RAKSHA

**Latest training result, 11 November:** [Lampang native-ESI benchmark](LAMPANG_BENCHMARK_REPORT.md): 27 configurations, 41 policies, 80.51% selected held-out accuracy, 95% target unmet. No serving-model replacement.

**Later free-data follow-up:** [Expanded search and verified Lampang download](FREE_DATASET_SEARCH_2026_11_10.md) found a new 45,245-row directly downloadable native-ESI source. The original review below describes the earlier search; its metadata-only acquisition statement does not describe that follow-up.

Reviewed **10 November 2026** against the current application, existing experiments, official repositories, study papers, public dictionaries and access terms. This is a scoped evidence review, not a claim to have exhausted every dataset worldwide. Recommendations are judgments about suitability, not measured model improvements.

**For the current adult expert-KTAS task, Moon remains the best verified open label source. NEDIS is the strongest larger same-scale access lead found. For a separate large adult ESI model, the best verified route is MIMIC-IV-ED for development plus MC-MED for independent external evaluation. For RAKSHA's eventual Indian community/referral use, local clinician-labelled validation is still necessary.**

## How suitability was assessed

The comparison uses nine practical criteria: target definition and label provenance; population and care setting; observations available at prediction time; coverage of RAKSHA's eleven inputs; missingness and rare classes; patient/site/time identifiers; access and permitted reuse; real independent records rather than derivatives; and an evaluation design that matches the intended use. Unknown properties are not scored as present. A large count cannot compensate for a different prediction target or measurements recorded after the decision.

The current model predicts **expert KTAS levels 1–5** for an adult research population. Its fields are age, SpO2, respiratory rate, temperature, heart rate, systolic/diastolic BP, pain score, AVPU-style mental status, injury and free-text chief complaint. The broader product connects ASHA/ANM assessment to PHC and onward referral. These are related but distinct tasks: ED acuity is not itself an independently validated community referral decision.

## Recommendation by purpose

| Purpose | Best candidate reviewed | Size and evidence | Main condition |
|---|---|---|---|
| Preserve the exact current supervised task | [Moon expert KTAS](https://doi.org/10.1371/journal.pone.0216972) | 1,267 released records, already acquired | Small, repeatedly inspected cohort; cannot serve as fresh validation |
| Expand KTAS at multicentre scale | [NEDIS / Chang 2023](https://pmc.ncbi.nlm.nih.gov/articles/PMC10465866/) | 11,952,887 included adult visits in the published study, 151 EDs | Approved extract required; routine KTAS, not independent expert labels |
| Develop a large adult native-ESI model | [MIMIC-IV-ED 2.2](https://physionet.org/content/mimic-iv-ed/2.2/) | 425,087 documented ED stays; strong intake-field overlap | PhysioNet credentials, required training and DUA; ESI stays separate from KTAS |
| Independently evaluate that adult ESI model | [MC-MED 1.0.1](https://physionet.org/content/mc-med/1.0.1/) | 118,385 visits, 70,545 patients, Stanford | Credentialed; monitored-bed selection; preserve as untouched external data |
| Large pediatric ESI research | [PECARN Registry 2012–2021](https://pecarn.org/datasets/) | 5,831,284 documented visits across 12 contributing sites | Research agreement and IRB approval/exemption; public dictionary has major input/timing gaps |
| Indian trauma-specific auxiliary research | [TITCO-I](https://github.com/titco/titco-I) | 16,000 patients / 193 columns documented by consortium | Admitted trauma cohort; no five-level triage target; source policy applies |
| Indian referral-workflow collaboration | [TNHSP TAEI](https://tnhsp.org/pages/view/TAEI_Application) and [Rajasthan assisted telemedicine](https://doi.org/10.1016/j.pmedr.2026.103645) | TAEI count unverified; Rajasthan study has 8,374 records including 4,401 intervention teleconsultations | Request/approval routes; native referral targets need review |
| Open, already available native pediatric benchmark | [Seiger Manchester release](https://doi.org/10.1371/journal.pone.0083267.s002) | 60,735 workbook rows verified in the previous search | Different population and MTS target, substantial missingness and discriminator shortcut |

Counts above distinguish published cohort/documentation totals from patient files actually inspected. This search acquired **public metadata only**, not new patient records.

## Adult ESI: strongest research route

[MIMIC-IV-ED](https://physionet.org/content/mimic-iv-ed/2.2/) contains original nurse acuity, six initial vital signs, pain and complaint text. Age needs the authorized linked core patients table; dedicated mental status and injury inputs are absent. The [triage dictionary](https://mimic.mit.edu/docs/iv/modules/ed/triage.html) documents Fahrenheit temperature and irregular pain strings. The project's existing `prepare_mimic_ed.py` already handles reviewed units, joins, target isolation and quality flags; the open demo exercises the importer but is too small for a meaningful final model.

[MC-MED](https://physionet.org/content/mc-med/1.0.1/) adds an independent Stanford cohort from 2020–2022. It documents 117,858 labelled visits plus 527 unknown ESI values, before any further eligibility exclusions. The visits table has age, chief complaint and six explicitly initial triage vitals; triage temperature is Celsius. Intake pain, AVPU and injury are absent. Its supplied random and chronological splits preserve patient separation; the chronological split removes overlapping visits. Selection for monitored beds, pandemic-era collection and perturbed/topcoded age limit generalization. See the [data descriptor](https://doi.org/10.1038/s41597-025-05419-5).

**Proposed experiment after authorized access:** compare the eight shared predictors—age, six vitals and complaint text—on native ESI. Develop and select within MIMIC training patients, retain a MIMIC internal test, then evaluate once on the prespecified MC-MED external partition without tuning to it. Later vitals, discharge diagnoses and outcomes must not be backfilled as intake features. A nine-input MIMIC experiment can separately assess pain, but cannot assume MC-MED supplies intake pain.

Both resources require credentials/training and signed agreements. MIMIC's [derived-data/model guidance](https://mimic.mit.edu/docs/community/derived.html) also governs sharing models trained on it; this recommendation does not establish unrestricted weight export or application deployment rights. Full files have not been acquired and no agreement has been signed on the user's behalf.

## KTAS: larger data with the right scale

The [NEDIS federated study](https://pmc.ncbi.nlm.nih.gov/articles/PMC10465866/) documents a much larger multicentre population with initial/final KTAS, age, vital signs, AVPU, disease/trauma and arrival information. Pain and usable complaint text in an eventual approved extract remain unverified. Its published task predicts **KTAS revision**, using initial KTAS as a predictor; it is not evidence of five-class expert-label prediction. Final KTAS can reflect deterioration and must not be assumed to be the true urgency at arrival. The [NEDIS validation paper](https://doi.org/10.1371/journal.pone.0205836) describes proposal review for academic access; current international eligibility, extract fields and reuse terms need confirmation.

[Song's 133,198-visit cohort](https://www.mdpi.com/2075-4418/16/6/954) is a smaller author/institutional collaboration option with documented BP, HR, RR, temperature, age and pain. Other current RAKSHA inputs are not established by its modelling schema. Its reported **67.4% exact** and **94.7% within one level** are different metrics; the latter cannot satisfy a 95% exact-class goal. Routine KTAS must retain distinct provenance from the expert reference labels in Moon.

Neither source is a verified larger open **expert-adjudicated** KTAS replacement. The practical way to retain that target is to obtain approved intake records and have qualified clinicians assign/review initial KTAS independently of later outcomes. A prespecified sample with independent reviews and resolved disagreements can test label quality; adding millions of routine labels alone does not guarantee better expert-label accuracy.

## Pediatric scale: what the PECARN dictionary actually contains

The downloaded [public specifications workbook](https://pecarn.org/wp-content/uploads/2026/02/PECARN-Registry-v1-PUD-Dataset-Specifications.xlsx) contains annual EDVISITS counts summing exactly to **5,831,284**, matching the [registry listing](https://pecarn.org/datasets/). `TriageCategory` is explicitly ESI 1–5. `PersonID` supports investigating repeated patients; encounter/year keys are documented. Actual class counts, measurement completeness and identifier stability have not been verified against approved patient files.

Importantly, its published variables contain BP, HR, RR and temperature, but **no SpO2 or free-text chief complaint**. Pain and GCS are separate repeated-assessment tables with minutes from ED arrival; no triage-decision timestamp is exposed in EDVISITS. They cannot automatically be treated as initial inputs, and GCS cannot simply be renamed to AVPU. The public EDVISITS schema also lacks a hospital identifier despite multisite collection. It is a strong pediatric access lead, with a research agreement/IRB pathway, rather than a drop-in RAKSHA model source. [Saved metadata audit](PECARN_REGISTRY_METADATA_REVIEW.json).

## Indian population and referral fit

[TITCO-I](https://github.com/titco/titco-I) is the strongest newly identified public Indian trauma auxiliary source in this review. Its original cohort covers four urban public hospitals, with initial SBP/SpO2/RR/HR/GCS, injury/transport context and later outcomes. The codebook explicitly gives some zero vital values severe-physiology meanings; replacing every zero with normal or missing would be wrong. It contains neither a general five-level triage target nor the current full input set. First recording after hospital arrival is also not proof of availability before treatment or at ASHA assessment. [Saved codebook audit](TITCO_I_METADATA_REVIEW.json).

The repository supplies CC BY 4.0 and a [data policy](https://raw.githubusercontent.com/titco/titco-I/master/POLICY.md). The latter requires cohort-wide use and additional permission for separate centre-specific use, especially outcomes/mortality. A hospital-specific experiment should not be planned as automatically authorized by the licence alone. No TITCO patient files were downloaded.

[TNHSP TAEI](https://tnhsp.org/pages/view/TAEI_Application) is a closer referral-schema lead: it lists symptoms, injury, triage time, BP, SpO2, RR, temperature, GCS and referral/disposition fields. However, transformations, sample size and usable urgency labels are unknown; listed training links lead to request forms. The [108 dataset page](https://tnhsp.org/pages/view/108_Application) lists transport priority/referral information but lacks the current intake vitals. Neither page establishes five-level KTAS equivalence or operational-use permission.

The [Rajasthan study](https://doi.org/10.1016/j.pmedr.2026.103645) is the closest newly found ASHA/ANM-to-physician workflow match. It is an access-request lead for native referral evaluation, with repeated follow-ups and few referrals, not an open five-class KTAS source. For deployment, RAKSHA needs locally approved records labelled for its actual decision, appropriate language/measurement coverage, and prospective evaluation of missed urgent cases and referral outcomes.

## Why other large or easy datasets did not win

| Source | Material reason |
|---|---|
| Yale 560,486 released visits | Already tried; original task admission, vitals can average up to rooming, source licence/reuse unclear and KTAS transfer did not improve |
| Iranian 143,582 released rows | Already tried; sparse vitals, undocumented target equivalence, failed useful KTAS improvement |
| NHAMCS expanded | Already tried; 80,148 eligible native CDC urgency visits. The latest selected accuracy was 61.32% with weak high-acuity recall. Coded reasons differ from app complaint text. [Local report](NHAMCS_EXPANDED_REPORT.md) |
| K-MIMIC nationwide | 287,274 is an ICU-admission count, not labelled general ED rows; `ACUITY` scale unspecified; secure approved access and ICU selection |
| AI-Hub ED conversation | Official table has only KTAS 3–5, with much later-stage audio; Korean domestic eligibility and secure access restrictions |
| Manchester 60,735 | Useful separate pediatric research; 48–61% vital missingness and triage-selected discriminator. [Audited report](NEW_DATASET_SEARCH_2026_11_10.md) |
| UPMC transfer / COVID / NEWS / sepsis / ICU corpora | Different outcomes, populations or post-intake data cannot become five-level urgency labels by renaming |
| PMR-Bench | Useful message-ranking research, but six-level/pairwise tasks, public synthetic/Reddit components and proprietary real portal data; not the current measured-intake target. [Paper](https://arxiv.org/abs/2601.13178) |
| Synthetic, rule-labelled, translated or augmented triage sets | Can help software tests or exploratory language work, but do not add independently labelled real clinical validation records |
| WHO emergency-care dictionary and aggregate government statistics | Can guide data collection or planning; do not supply supervised patient encounters |

## Concrete next steps

1. **If retaining expert KTAS:** retain the current source and evaluation history; pursue an approved NEDIS/hospital extract with the required input fields and an expert-reviewed initial-label subset. Keep routine and expert provenance separate. Do not use final/discharge classifications as initial truth.
2. **If developing native ESI as a separate research model:** obtain authorized MIMIC-IV-ED, linked core patients and MC-MED files. Use the existing MIMIC importer; define the reviewed MC-MED intake adapter after inspecting authorized files. Freeze the external evaluation protocol before training.
3. **For the actual RAKSHA referral workflow:** prioritize an Indian PHC/ASHA partnership, with TNHSP/Rajasthan as leads. Record intake time, units, measurement availability, initial urgency/review provenance, referral reason/destination and later outcomes separately. Do not make a future outcome an intake feature.
4. Evaluate five-class accuracy **together with** class-specific recall, missed high-acuity cases, macro-F1, calibration, patient separation and external-site performance. The source selection and training procedure must be fixed without optimizing against a repeatedly inspected final test.

**No reviewed source guarantees 95% exact accuracy, and no new model accuracy was measured during this search.** The independent clinical target and evaluation quality take precedence over obtaining a superficially larger percentage.

## Work completed in the repository

- Updated `backend/ml/data/dataset_catalog.json` with new candidates and corrected source-specific caveats.
- Added this report, `BEST_DATASET_RECOMMENDATION.json`, and metadata audits for PECARN and TITCO-I.
- Saved only public documentation under ignored `output/datasets/pecarn_registry_metadata/` and `output/datasets/titco_i_metadata/`; dictionary/source versions and hashes are recorded.
- Linked this decision review from the data README and previous search documentation.
- Verified JSON consistency, dictionary counts/keys and unchanged active model/original KTAS data hashes. No training, patient-data access, account creation, agreement execution, external contact, form submission or application-field change was performed.
