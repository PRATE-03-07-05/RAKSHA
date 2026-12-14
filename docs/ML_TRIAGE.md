# RAKSHA KTAS research decision-support pipeline

Current version **3.0.0**, schema **ktas-v2**. The model predicts original expert KTAS levels 1–5. Lower numbers indicate greater urgency. RAKSHA workflow risk and referral actions remain independently rule-based. Current measured results and the full change log are in [ACCURACY_IMPROVEMENT_REPORT.md](ACCURACY_IMPROVEMENT_REPORT.md); exact outputs are in [KTAS_IMPROVEMENT_RESULTS.json](KTAS_IMPROVEMENT_RESULTS.json).

The subsequent [dataset search and missingness audit](DATASET_SEARCH_REPORT.md) covers external KTAS/ESI sources, the tested MIMIC ESI importer and hospital-transfer trade-offs. It retains the active expert-KTAS model; the public demo is used for import validation only.

The [second dataset search and training experiment](EXTERNAL_DATASET_RETRY_REPORT.md) acquires 143,582 open Iranian ED rows, trains a native source-grade neural network and tests frozen hidden features on KTAS. Recall improves but accuracy and undertriage trade-offs prevent promotion. Current version 3.0.0 remains active.

The [4 November neural activation/optimizer experiment](NEURAL_ACTIVATION_OPTIMIZER_REPORT.md) acquires Yale's public source, compares ReLU/tanh/sigmoid with Adam/momentum SGD and tests activation-aware frozen transfer. Sigmoid/Adam improves the neural development result to 67.72%, while grouped nested and hospital-transfer results retain the current classical model as active.

The [NHAMCS benchmark](NHAMCS_BENCHMARK_REPORT.md) trains seven source models on official CDC data with a later-year 2022 test. Its native immediacy labels and coded reason inputs form a separate research task; highest observed accuracy is 60.16% and the ReLU neural result is 50.71%. These are not KTAS improvement claims.

## Reviewed inputs

| Input | Original field | Treatment |
|---|---|---|
| age | Age | Years; fractional values preserved |
| spo2 | Saturation | Percent; missing stays missing |
| respiratory_rate | RR | Per minute |
| temperature | BT | Celsius interpretation; original codebook does not explicitly state unit |
| heart_rate | HR | Per minute |
| systolic, diastolic | SBP, DBP | Recorded mmHg |
| pain_score | NRS_pain | Recorded 0–10; missing differs from observed zero |
| mental_status | Mental | 1 ALERT, 2 VOICE, 3 PAIN, 4 UNRESPONSIVE |
| injury | Injury | 1 NO, 2 YES |
| chief_complaint | Chief_complain | Original English text |

There are 11 predictors: eight numeric, two categorical and one text field. Site, row identifiers, expert/nurse labels, diagnosis, disposition, length of stay, error group and mistriage are excluded.

The source Pain field contradicts its codebook: records contain 0/1 while the codebook defines 1=pain, 2=non-pain. Undocumented 0 remains UNKNOWN. Pain presence is retained as clinical context and excluded from predictors pending source clarification. No clinical inputs or expert labels are fabricated.

Bundled public data: `backend/ml/data/ktas_triage.csv`, 1,267 rows. Provenance, original source links, attribution, hashes and quality flags: `ktas_provenance.json`. Reproduce the richer conversion with `python -m ml.data.prepare_ktas --source path/to/KTAS_full_dataset.csv`.

Source: Moon et al. (2019), [PLOS ONE, doi:10.1371/journal.pone.0216972](https://journals.plos.org/plosone/article?id=10.1371/journal.pone.0216972), CC BY 4.0. Retain authors/source/license attribution and describe transformations when redistributing.

## Training and evaluation

From `backend`:

```powershell
python -m ml.training.train --jobs 1
python -m ml.evaluation.evaluate
python -m ml.evaluation.evaluate --artifact ml/models/ktas_neural_network.joblib
python -m ml.evaluation.report_improvements --plot
```

Default inner/outer fold counts are both 3; `--cv-folds` and `--outer-folds` configure them. Seed is 42. The reused stratified 80/20 development split preserves the same 254 holdout rows as earlier work. Shared full-intake signatures are purged from training before any selection. The current report records the resulting training count and zero overlap.

Steps run in order:

1. Compare complaint text + BP.
2. Add pain rating, mental status and injury.
3. Compare original, partial and equal-class neural exposure.
4. Evaluate 11 predeclared model/parameter configurations and select by training-fold scores.
5. Repeat complete selection inside each outer fold of grouped nested evaluation.
6. For each held-out hospital, select/fit using only the other hospital; purge shared signatures.
7. Save the generic selected pipeline, separate best neural model, measured reports and histories.

The objective is **0.4 macro-F1 + 0.3 accuracy + 0.3 recall of levels 1–2 together**. This research objective differs from the historical blend. Report accuracy, balanced accuracy, exact class-specific recall/precision and intervals, urgent recall/precision, under-triage, ordinal error, weighted kappa, Brier score and log loss. Probabilities remain uncalibrated.

Numeric medians, missing indicators, scaling, categorical encoding, complaint TF-IDF vocabulary and optional neural text SVD are fitted within training folds. The MLP splits its inner validation before learning any of those transforms, resamples only training rows, chooses epoch count using validation log loss, then refits fresh preprocessing/weights on all outer-training rows.

Full intake signatures are grouped because the source releases no stable patient identifier. Future imports may supply pseudonymous patient groups. This prevents identical inputs crossing folds but cannot prove that different encounters are patient-independent.

## API and offline behavior

`POST /triage/assess` accepts the reviewed fields. New categories default to UNKNOWN. Contradictory pain answers and invalid ranges/categories are rejected. Responses carry native KTAS level/probabilities, active family, model version, used features, missing inputs and global training-permutation indicators. Explanations describe the model overall, not causal or patient-specific attribution.

Risk level, risk score, red flags, workflow recommendation and rule version are independent from the model. Non-alert AVPU observations have explicit workflow guards; the clinician makes the final decision. No model-derived five-to-four-class conversion is performed.

Metadata is persisted in `assessments.decision_support`; raw observations are stored in `input_snapshot`. Record reload, clinician confirmation and sync preserve rich inputs and model family. Offline entry computes provisional rules and queues raw inputs only. After synchronization, the visible provisional result is replaced by the server result.

`GET /triage/model` reports Lampang worker readiness for the assessment screen. Legacy KTAS schema, features, model family and dataset provenance are listed under `models.KTAS` when an artifact is loaded. KTAS artifacts are cached per process and require a restart after training. Children aged 15 or younger, known pregnancies, incompatible artifacts and inference failures use rules.

## Future records

Use the header-only `backend/ml/data/new_records_template.csv` and metadata template. With reviewed, appropriately authorized de-identified records:

```powershell
python -m ml.data.import_records --data records.csv --metadata reviewed_metadata.json --output ml/data/reviewed_new_records.csv
```

Expert KTAS labels, Celsius units, reviewer, population and usage authorization are required. Different triage scales must remain separate. The importer validates and writes a separate dataset/provenance sidecar; it does not merge, train or deploy automatically. No additional records were added in this work.

## Deployment and limits

Active artifact: `backend/ml/models/triage_model.joblib`. Standalone neural artifact: `ktas_neural_network.joblib`. Working artifacts/metrics are gitignored; exact measured reports are retained under docs. The historical 2.0 and 2.1 reports remain as historical baselines.

Train with the sklearn version used to serve the model. Docker pins dependencies, so train inside its backend container; startup training is an explicit `RAKSHA_TRAIN_KTAS=true` research opt-in. Restart the backend to reload weights. Apply the earlier `alembic upgrade head` migration for an existing installation; the richer fields use existing JSON snapshots.

English complaint text is the supported research input. The BT unit interpretation, pain-code conflict, small rare-class sample and absence of patient IDs remain material limitations. Hospital-transfer results and nested evaluation must be considered alongside the reused development score. Independent validation in the intended Indian community-care population remains outstanding.

## Neural optimization research, 9 November 2026

The [subsequent boosted/neural comparison](KTAS_BOOSTING_REPORT.md) adds XGBoost, fixed probability fusion and complete grouped nested model selection. The completed experiment's strongest observed development score is 73.62%; the training-selected policy scores 72.05%, and nested selection scores 68.11%. Urgent recall and hospital transfer remain weak. The report also records the excluded CatBoost attempt, whose checkpoint failed repeat native reloads on Windows. These findings do not meet the 95% goal or justify replacing the active model.

For the subsequent new-source experiment, see [Danish ED dataset results](DANISH_ED_BENCHMARK_REPORT.md). The project now includes a checksum-pinned native-colour importer, three neural configurations, five classical controls and earlier-to-later cohort evaluation. Best neural accuracy was 36.04%; highest observed accuracy 38.01% remained below the 39.55% majority baseline. These HAPT/DEPT metrics are not KTAS accuracy, and research artifacts remain isolated from serving.

The [optimization report](NEURAL_OPTIMIZATION_REPORT.md) records nine fixed neural configurations: L-BFGS, stronger L2 regularization, milder class weights, richer complaint text, and fixed-seed probability ensembles. New Adam experiments group identical inputs during internal early stopping as well as outer evaluation. Original artifact inference remains compatible.

The requested 95% exact accuracy was not achieved. The training-CV-selected model scored 66.54% on the reused development split; the strongest new development result was 70.08%. Grouped nested selection accuracy was 65.51%. Several networks memorized all training labels without matching that performance on unseen folds. These results do not support replacing the active model.

For an isolated research environment, install `backend/ml/training/requirements-optimization.txt` (Python >=3.11). From `backend`, reproduce with:

```powershell
python -m ml.training.accuracy_optimization
python -m ml.evaluation.report_optimization
```

The runner saves research outputs under `output/datasets/ktas_accuracy_optimization/`, records the selection decision before development evaluation, checks active model hashes, and writes `docs/NEURAL_OPTIMIZATION_RESULTS.json`. The research checkpoint uses a separate schema and is not a serving artifact. Backend serving dependencies and clinical workflow rules are separate from these experiments.

## Hybrid and ordinal follow-up

The [combination report](HYBRID_COMBINATION_REPORT.md) compares six experts and eleven fixed policies: a neural control, four-head ordinal neural model, word/character logistic regression, RBF SVM scores, ExtraTrees, a vitals-only boosting model, voting, learned blend weights, and stacking. Original expert KTAS remains the target.

Learned weights and stackers use grouped out-of-fold expert predictions recreated within each policy-selection partition. Complete selection is repeated inside outer grouped folds; hospital tests select and fit using only the other hospital. The same previously inspected source data is used, so these are exploratory results.

Using the same optional research requirements, run from `backend`:

```powershell
python -m ml.training.hybrid_experiments
python -m ml.evaluation.report_hybrid
```

Checkpoints are saved under `output/datasets/ktas_hybrid_combinations/` with schema `ktas-hybrid-research-v1`. Reports preserve exact accuracy, urgent recall and less-urgent prediction errors together. Clinical workflow rules remain independent; the experiment checks that active artifact hashes are unchanged.

## Alternative learning approaches, 9 November 2026

The [alternative-learning report](KTAS_ALTERNATIVE_REPORT.md) compares additive splines, mixed-data case retrieval, an urgent-first classifier hierarchy, and binned/text Naive Bayes with linear/neural controls and fixed probability means. Numeric support masks ignore fields with no training variation. All dictionaries, bins, scales, spline bases and masks are fitted within each training partition.

Fourteen policies were evaluated. The highest observed development accuracy was 72.05% (spline/neural mean), while training-only selection chose the hierarchy at 70.08%. Complete nested selection reached 68.19%, one additional correct prediction versus the preceding 68.11% procedure. The earlier 73.62% development result remains higher; 95% remains unachieved. These are exploratory comparisons on previously inspected records, with weak hospital-transfer performance. No serving model or workflow rule was replaced.

From `backend/`, using the existing optional research requirements:

```powershell
python -m ml.training.alternative_experiments --jobs 3
python -m ml.evaluation.report_alternatives --results ../output/datasets/ktas_alternatives/results.json --docs-dir ../docs
```

Artifacts use schema `ktas-alternatives-research-v1` under ignored `output/datasets/ktas_alternatives/`. Case-based models retain the public training intake records locally. Aggregate reports and verification are in `docs/KTAS_ALTERNATIVE_*.json` and `docs/KTAS_ALTERNATIVE_REPORT.md`.

## Expanded real-data experiment, 10 November 2026

The subsequent [additional dataset search](NEW_DATASET_SEARCH_2026_11_10.md) acquired the original pediatric Manchester MTS workbook (60,735 rows, CC BY 4.0) and UPMC trauma-transfer CSV. Their targets remain separate from adult expert KTAS; the MTS selected discriminator and later outcomes are excluded from the proposed primary experiment. `python -m ml.data.review_mts --reader-dir ../output/dataset_readers` audits the XLS source using optional `xlrd`. This search changes research tools and documentation only; it provides no new training score or serving artifact.

The [larger CDC data report](NHAMCS_EXPANDED_REPORT.md) adds 2015-2018 NHAMCS records and two additional patient reason codes, producing 80,148 eligible visits from 144,101 released records. Native missing-value XGBoost, hashed reason tokens, training-only reason TF-IDF/SVD, neural classifiers and fixed ensembles were tested with recent versus expanded training history. The final expanded refit uses 71,737 visits; the same 8,411 visits from 2022 evaluate both regimes. That year has been inspected in earlier experiments, so this remains exploratory temporal reuse.

Selected-model accuracy changes from 61.04% to 61.32% (+24 correct visits), while immediate/emergent recall drops from 22.44% to 19.50%. The paired masked-hospital accuracy interval includes zero improvement. These are native NHAMCS urgency categories, including CDC-rescaled hospital triage systems; they are not expert KTAS. The current app also does not collect these five coded reasons, and no unvalidated complaint-to-code mapping was added. The 95% goal remains unmet; no model or workflow rule was promoted.

From `backend/`, using the optional boosting research environment:

```powershell
python -m ml.data.prepare_nhamcs_expanded
python -m ml.training.nhamcs_expanded_benchmark --package-dir ../output/dataset_readers
python -m ml.evaluation.report_nhamcs_expanded --results ../output/datasets/nhamcs_expanded_models/results.json --data ../output/datasets/nhamcs_expanded/native_intake.csv --docs-dir ../docs
```

Research checkpoints use `nhamcs-expanded-research-v1`, are kept under ignored output directories and are rejected by the KTAS loader. The data report records author-request-only larger datasets found in the renewed search. See `NHAMCS_EXPANDED_VERIFICATION.json` for the 301-test regression result and verification of twelve saved models/eighteen policy evaluations.
