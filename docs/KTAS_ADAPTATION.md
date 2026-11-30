# KTAS adaptation: what changed and where

> This documents the earlier adaptation and neural baseline. The latest implementation and measured results are in [ACCURACY_IMPROVEMENT_REPORT.md](ACCURACY_IMPROVEMENT_REPORT.md); the current input schema is ktas-v2.

The assessment form now collects inputs matching the public KTAS research data, and training uses the original five-class expert target. KTAS research predictions are shown beside the existing rule-based RAKSHA workflow assessment. There is no automatic mapping from five KTAS classes to four RAKSHA categories.

| Area | Files | Change |
|---|---|---|
| Training data | backend/ml/data/ktas_triage.csv, ktas_provenance.json, ktas.py | Bundle attributed public data; validate original targets; preserve missingness, fractional ages and source metadata |
| Input schema | backend/ml/preprocessing/features.py, pipeline.py | Five numeric inputs; preprocessing fitted inside the saved pipeline |
| Model training | backend/ml/training/train.py, neural_network.py | Compare three classical classifiers and a balanced MLP with/without SpO2; training-only CV; held-out evaluation; provenance and versioned artifacts |
| Evaluation | backend/ml/evaluation/metrics.py, evaluate.py; docs/KTAS_BASELINE.json | Native five-level metrics, per-class recall intervals, under-triage, probability metrics and majority baseline |
| Inference | backend/ml/inference/loader.py | Validate KTAS schema/library version; load selected input set; return original labels, missing inputs and probabilities |
| Assessment API | backend/app/schemas.py, services/triage.py, routers/triage.py | Separate KTAS metadata from rule-based risk; fall back for unsupported inputs/populations |
| Persistence | backend/app/models.py, migrations/versions/0002_ktas_metadata.py, routers/records.py | Store prediction metadata and reload it in patient records and confirmation responses |
| Offline sync | backend/app/services/sync.py, src/store/backend.ts | Reassess raw observations; retain KTAS result; replace provisional client result; flush ledger timestamps before serialization |
| Assessment form | src/pages/FieldWorker.tsx | Read-only recorded age; SpO2, Celsius temperature, HR, RR; separate optional BP/weight; remove unsupported overall-severity selector |
| Prediction display | src/components/KTASResult.tsx, src/pages/RecordPages.tsx, src/lib/types.ts | Display original KTAS level separately, probability caveat, missing measurements and model features |
| Celsius consistency | src/lib/triage.ts, pages/Landing.tsx, pages/RecordPages.tsx, store/backend.ts, data/seed.ts | Correct temperature units in numeric demo observations, entry, offline rules, displays and summary |
| Startup/dependencies | backend/entrypoint.sh, backend/.env.example, docker-compose.yml, requirements.txt | Explicit KTAS research-training opt-in; root requirements use backend dependency list |
| Tests | backend/tests/test_ml.py, test_triage.py, test_ktas_migration.py, conftest.py | Native labels, fallback, schema mismatch, metadata persistence, sync, rule separation, Celsius validation and migration preservation |

## Form behavior

Age comes from the patient record. The four model vital fields are optional; unmeasured readings stay blank. The model requires at least one measurement among its selected vital inputs. The current selected neural network uses all five inputs, including SpO2. Symptoms, chief complaint, pregnancy, conditions, BP and weight remain clinical context; this numeric model does not learn from them.

Temperatures are entered, stored and displayed in Celsius. Existing database readings are not bulk-converted because the backend already required Celsius. Historical narrative notes explicitly written in Fahrenheit remain historical text. The offline result stays provisional and is replaced by a fresh server assessment after synchronization.

## Original classical baseline

The original baseline used an 80/20 stratified split (1,013 train / 254 test), seed 42 and five-fold CV. Selection considers macro-F1 and recall of levels 1–2 together. The original selected candidate was Logistic Regression without SpO2.

- Held-out accuracy: 22.83%.
- Held-out macro-F1: 0.2005.
- Recall of the union of levels 1–2: 65.31%.
- Exact level-1 recall: 60%, based on only five test examples; its 95% interval is approximately 23–88%.
- Majority-class baseline accuracy: 38.58%.

The model's poor performance is explicitly recorded, including its lower accuracy than the majority baseline. These results support further research, not clinical deployment. Important triage information such as chief-complaint interpretation, pain and mental status is absent from this initial numeric model. Population transfer and independent local validation remain unresolved.

The training script and report record actual package versions and the data hash. Repeat training in the serving environment: local scikit-learn and Docker's pinned version may differ. The loader rejects incompatible artifacts and uses rules.

## Current neural-network extension

The active local artifact is now a 5→16→8→5 MLP neural network, selected using the same training-only CV protocol. CV blend is 0.4243, development-holdout accuracy 26.38% and macro-F1 0.2411. Accuracy remains below the majority baseline, and the combined level-1/2 recall remains 65.31%. This reused holdout is a development comparison. See [the detailed implementation](NEURAL_NETWORK_IMPLEMENTATION.md) and [measured results](KTAS_NEURAL_NETWORK_RESULTS.json).

The final network searched 66 epochs, selected epoch 36 using 861 inner-training / 152 validation rows, and refitted on all 1,013 training records for 36 epochs. Records and the result UI now preserve and display its neural model family. The neural extension passes 78 backend tests and the frontend build.

## Apply to an existing installation

From `backend`:

```powershell
alembic upgrade head
python -m ml.training.train --jobs 1
python -m ml.evaluation.evaluate
```

Restart the backend after training to refresh its model cache. Build the frontend from the repository root with `npm run build`. Docker startup applies migrations; train inside the container if using Docker.

The current workspace already has a locally trained artifact under `backend/ml/models/`. It is gitignored; data, provenance, training code and the baseline report make it reproducible. The existing live database has not been migrated during this change.

## Verification — 3 November 2026

- Backend: all 66 pytest tests passed, including KTAS inference, schema rejection, population fallback, independent workflow risk, record reload, confirmation, offline sync and migration preservation.
- Frontend: TypeScript check and Vite production build passed. Existing chunk-size/dynamic-import warnings remain.
- Alembic: a temporary fresh SQLite database upgraded through 0001 and 0002. The migration test also verifies preserving an existing assessment and handling an already-present column.
- Actual local trained artifact: loaded successfully and returned a native KTAS prediction alongside independent CRITICAL workflow risk for a synthetic test request. An encounter containing only SpO2 correctly used rules because the selected model excludes that predictor.
- No running application database was altered. Apply the migration and restart the backend before using these changes against an existing installation.
