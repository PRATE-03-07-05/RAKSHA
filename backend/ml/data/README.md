# Reviewed KTAS data for RAKSHA

The [completed Lampang experiment, 11 November 2026](../../../docs/LAMPANG_BENCHMARK_REPORT.md) imports 42,474 adult native-ESI records with `prepare_lampang.py` and compares 27 configurations/41 policies through `lampang_benchmark.py`. Final exact accuracy is **80.51%** for the selected ensemble, **79.00%** for the best neural network and **70.04%** for the eight shared inputs. The 95% target was not reached; ESI 5 recall is zero. Serving KTAS artifacts are unchanged. The search descriptions below are historical acquisition notes.

The [expanded free-dataset search](../../../docs/FREE_DATASET_SEARCH_2026_11_10.md) acquired and audited a new **45,245-row Lampang ESI workbook**, including 42,474 records aged 16+. It has age, six vitals, pain, GCS and coded complaints under CC BY 4.0. This is a separate native-ESI research candidate; no importer, training, target pooling or serving replacement was performed. Source metadata discrepancies, quality flags and missing patient/date identifiers are documented.

The bundled `ktas_triage.csv` retains all 1,267 public records and original expert KTAS levels 1–5 from Moon et al. (2019), [PLOS ONE doi:10.1371/journal.pone.0216972](https://journals.plos.org/plosone/article?id=10.1371/journal.pone.0216972). Authors: Sun-Hee Moon, Jae Lan Shim, Keun-Sook Park, Chon-Suk Park. License: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Retain attribution and describe modifications when redistributing.

Use `prepare_ktas.py` to reproduce conversion from the unchanged original full CSV. It adds BP, pain rating, mental status and injury to the prior research view, preserves missing measurements/fractional ages and maps reviewed source categories. The provenance JSON records original URLs/hashes and current conversion details.

Predictors: age, spo2, respiratory_rate, temperature, heart_rate, systolic, diastolic, pain_score, mental_status, injury, chief_complaint. Target only: ktas_expert. Row/site metadata are excluded from predictors.

Mental mapping: 1 ALERT, 2 VOICE, 3 PAIN, 4 UNRESPONSIVE. Injury mapping: 1 NO, 2 YES. The Pain codebook defines 1 YES and 2 NO, while source data contains 0/1: undocumented 0 is UNKNOWN. Pain presence is clinical context only, excluded from predictors. Missing pain score remains blank rather than zero.

Source temperature is interpreted as Celsius from observed values; its unit is not explicitly stated in the released codebook. Measurements are not clipped or replaced with normal values. Missingness is handled in training folds.

Future records: `new_records_template.csv` is header-only; remove optional patient_group/encounter_id columns if unavailable. If supplied, patient groups must be complete and pseudonymous and encounter IDs must be unique. Fill the metadata template with reviewed source, authorization, population and expert-label information. Use:

```powershell
python -m ml.data.import_records --data records.csv --metadata reviewed_metadata.json --output ml/data/reviewed_new_records.csv
```

The importer rejects incompatible scales, direct identifiers, invalid numerics/units and contradictory pain answers. It preserves unknowns and labels and writes a separate dataset with provenance; it never merges or deploys automatically. This change uses current KTAS only and adds no new patient records.

See `docs/ACCURACY_IMPROVEMENT_REPORT.md` and `docs/ML_TRIAGE.md` for evaluation and population limitations. The legacy synthetic generator remains separate from real KTAS training.

## External dataset review (3 November 2026)

The [best-dataset decision review, 10 November 2026](../../../docs/BEST_DATASET_RECOMMENDATION.md) compares target provenance, age/setting, intake fields, missingness, patient/site/time grouping, access and permitted reuse. New leads include approved NEDIS KTAS extracts, MC-MED for independent adult ESI evaluation, the 5.8-million-visit PECARN pediatric registry, public Indian TITCO-I trauma data and Indian referral collaborations. PECARN's public dictionary and TITCO's codebook/policy were acquired and audited; no new patient data or training was involved. The recommendation preserves the current expert-KTAS target and distinguishes the separate native-ESI route.

The [additional search, 10 November 2026](../../../docs/NEW_DATASET_SEARCH_2026_11_10.md) acquired a new pediatric Manchester workbook: **60,735 rows, 13 columns, five native MTS classes**, CC BY 4.0. `review_mts.py` reproduces checksum-pinned acquisition and aggregate auditing; optional `xlrd` is listed in `requirements-readers.txt`. Pediatric scope, missing vitals and the triage-selected discriminator prevent treating it as extra adult expert-KTAS labels. UPMC trauma transfer was also downloaded and profiled, with three other public candidate listings reviewed. No model was trained or promoted in this search.

The [expanded CDC experiment, 10 November 2026](../../../docs/NHAMCS_EXPANDED_REPORT.md) adds official NHAMCS 2015-2018 releases and RFV4/5 to the previous four-year source: 144,101 released visits, 80,148 eligible labelled visits. The shared columns/records from 2019-2022 were verified unchanged. `prepare_nhamcs_expanded.py` writes a separate native-target CSV. Six models and nine policies compare 27,620 recent-history versus 71,737 expanded-history training visits on the same 8,411 later visits. Selected accuracy changes from 61.04% to 61.32%, with immediate/emergent recall falling from 22.44% to 19.50%. These native CDC metrics do not measure expert-KTAS improvement; serving artifacts remain unchanged.

Earlier completed source experiment: [Danish ED benchmark, 9 November 2026](../../../docs/DANISH_ED_BENCHMARK_REPORT.md). `prepare_danish_ed.py` acquires checksum-pinned CC0 originals and imports five shared intake measurements with a separate `danish_triage_colour` target. Eight models were trained, including three neural networks. On 6,285 later-cohort records, highest observed accuracy was 38.01%, best neural accuracy 36.04%, and the majority baseline 39.55%. The earlier-CV-selected model scored 30.18%. HAPT/DEPT colours are never pooled into expert KTAS; no serving model was replaced. See the report for commands, missing features, unseen-blue handling and protocol-shift limitations.

See [the search/action report](../../../docs/DATASET_SEARCH_REPORT.md) and `dataset_catalog.json` for primary sources, access requirements and compatibility decisions. Original/derived external files live under ignored `output/datasets/` at the repository root. The Lee 2019 open workbook was downloaded and profiled, but lacks vital signs and expert labels suitable for this pipeline.

`prepare_mimic_ed.py` imports official local MIMIC-IV-ED triage/edstays and linked core patient tables into a separate **ESI** CSV, with provenance and quality counts. The official open demo has been exercised successfully. It is not a new expert-KTAS training source. Both the KTAS dataset loader and serving-artifact loader enforce target separation; no numerical ESI-to-KTAS mapping is used.

```powershell
python -m ml.data.prepare_mimic_ed --triage ../output/datasets/mimic_ed_demo_2_2/triage.csv.gz --edstays ../output/datasets/mimic_ed_demo_2_2/edstays.csv.gz --patients ../output/datasets/mimic_ed_demo_2_2/patients.csv.gz --output ../output/datasets/mimic_ed_demo_2_2/esi_research.csv
```

The full MIMIC-IV-ED database needs authorized PhysioNet access and a separate ESI modelling task or approved expert KTAS relabelling. The adapter accepts authorized local full tables with `--dataset-kind credentialed --authorization-note "<documented access basis>"`; keep these and derivatives under ignored `private_datasets/` and follow their data-use agreement. It never downloads credentialed files, trains or deploys automatically.

## Additional open source and trained transfer experiment

`prepare_iran_ed.py` imports [BaniHassan et al.'s Iranian ED release](https://data.mendeley.com/datasets/vhzyyktrz5/1), CC BY 4.0, preserving **iran_triage_grade** separately from KTAS. The original 143,582-row file produces 134,646 supported adult intake rows after duplicate removal. Severe measurement missingness, undocumented scale equivalence and only 12 adult grade-5 records limit its use. Original action/outcome flags and ICD-coded complaints are excluded from modelling.

`python -m ml.training.external_transfer` trains a native source network, discards its head, freezes its hidden layers and tests them against current inputs and random features using nested KTAS validation. No external grades become KTAS labels; the current model is unchanged. See [the completed experiment report](../../../docs/EXTERNAL_DATASET_RETRY_REPORT.md) for measured results, attribution and reproducible commands.

## Yale dataset and activation optimizer comparison

`prepare_yale_ed.py` imports the original [Hong, Haimovich and Taylor public processed release](https://github.com/yaleemmlc/admissionprediction) into a separate ESI dataset. It selectively reads nine reviewed columns from the 972-column RData, converts Fahrenheit and retains 558,018 labelled adult rows. The authors request citation of [their PLOS ONE paper](https://doi.org/10.1371/journal.pone.0201016). Released vitals average measurements up to rooming; no patient-independent or initial-triage clinical validation is claimed.

`python -m ml.training.neural_survey` compares six fixed neural configurations: ReLU/tanh/sigmoid with Adam or momentum SGD. It also tests frozen, activation-aware Yale features against current inputs and random features. No ESI target enters KTAS training. Source networks use a documented 100,000-row input-group training cap. The [completed report](../../../docs/NEURAL_ACTIVATION_OPTIMIZER_REPORT.md) gives results, limitations and conversion/training commands. Current serving models remain unchanged.

## CDC NHAMCS native immediacy benchmark

`python -m ml.data.prepare_nhamcs` downloads official 2019–2022 public-use SAS archives, validates source codes and exports 36,031 eligible records with the separate **nhamcs_immediacy** target. Initial vitals, pain and three coded patient reasons are used. Implied-decimal Fahrenheit, special missing codes and age provenance are handled explicitly. Diagnosis-derived injury fields and all later outcomes are excluded.

`python -m ml.training.nhamcs_benchmark` selects among seven fixed models using 2019–2020 training and 2021 validation, then refits on 2019–2021 and evaluates the held-out 2022 year. See [the report](../../../docs/NHAMCS_BENCHMARK_REPORT.md) for all model accuracies, class metrics, survey limitations and commands. This native target is explicitly rejected by the KTAS loader; no automatic target mapping or serving-model replacement occurs.
