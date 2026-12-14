# RAKSHA neural network: implementation and measured results

> Historical version 2.1.0 experiment. Current version 3.0.0 adds complaint text, BP, pain, mental status, injury, balancing/tuning and nested evaluation. Current artifact paths now contain the newer models. See [the latest accuracy-improvement report](ACCURACY_IMPROVEMENT_REPORT.md).

Implemented and trained on 3 November 2026. Model version **2.1.0**. The selected local research model is **neural_network_mlp/five_vitals**. Selection used training-only cross-validation; the existing development holdout did not select the winner.

## What was added

The new classifier is a small feed-forward multilayer perceptron (MLP), implemented using scikit-learn's real `MLPClassifier`. Its hidden weights are trained through backpropagation with Adam. The project estimator `BalancedMLPClassifier` supplies validation, class balancing and final refit around that implementation.

No TensorFlow, PyTorch or GPU dependency is needed. The code uses APIs available in the backend's pinned scikit-learn 1.6.1; actual local training and tests ran under scikit-learn 1.8.0 and Python 3.14.0. Retrain in the serving environment because artifact loading checks the sklearn version.

## Architecture

```text
age, SpO2, respiratory rate, temperature C, heart rate
                         |
               training-fitted median imputation
                         |
               training-fitted standard scaling
                         |
                    5 input values
                         |
                 16 ReLU hidden neurons
                         |
                  8 ReLU hidden neurons
                         |
                 5 softmax probabilities
                         |
                native KTAS level 1, 2, 3, 4 or 5
```

The architecture is **5 → 16 → 8 → 5**, with **277 trainable weights and biases**: `(5*16+16) + (16*8+8) + (8*5+5)`. ReLU supplies the hidden-layer nonlinearity. Softmax supplies five probabilities, which are uncalibrated.

The existing five-field assessment form supplies these inputs. Symptoms, pregnancy, chronic conditions, chief complaint and duration are not manufactured from unavailable training columns. Clinical context remains available to workflow rules and patient records.

## How training works

1. Load the attributed 1,267-row KTAS dataset and original expert labels. Exclude nurse labels, outcomes and metadata from predictors.
2. Use the same seed-42 stratified split as the earlier baseline: **1,013 training records and 254 development-holdout records**.
3. Compare Logistic Regression, Random Forest, Histogram Gradient Boosting and the new MLP. Compare each with five inputs and with SpO2 removed: **eight candidates, each using five-fold CV**.
4. Within each neural fit, split original training observations into an inner training subset and a 15% validation subset before preprocessing or resampling. The validation subset retains the original class mix.
5. Fit medians and scaling only on the inner training subset; apply those fitted values to validation.
6. At every epoch, resample existing inner-training rows so every class has as many examples as the most frequent class. Minority rows may repeat; values and labels are never synthesized. Validation and outer-test rows are never resampled into training.
7. Run one real MLP training epoch with backpropagation and Adam. Record training loss and validation log loss.
8. Allow up to **400 epochs**. Stop after **30 epochs** without at least **0.0001** improvement in validation log loss.
9. Start fresh weights with the same seed, fit preprocessing on all outer-training rows, and train for the epoch count selected above. Outer CV/test rows remain unseen.
10. Score outer CV predictions using `0.6*macro_F1 + 0.4*recall_of_union(KTAS_1,KTAS_2)`. Report exact class-specific recall separately.
11. Select the best candidate by CV. Fit it on the training split using the same inner-validation/refit procedure, then evaluate the fixed development holdout. Save a separate best-neural artifact even if another family wins overall.

At each training step, the network predicts probabilities, compares them with expert labels through cross-entropy loss, computes gradients by backpropagation and updates weights with Adam. L2 regularization discourages large weights.

| Setting | Value |
|---|---|
| Hidden layers | 16 and 8 neurons |
| Hidden/output activation | ReLU / softmax |
| Optimizer | Adam |
| Learning rate | 0.001 |
| L2 alpha | 0.01 |
| Batch size | At most 64 |
| Maximum epoch search | 400 |
| Early-stopping patience | 30 |
| Validation fraction | 15% |
| Seed | 42 |

## What happened in this run

The final selected network used **861 inner-training / 152 validation rows** during epoch selection. The search stopped after **66 epochs**, selecting **epoch 36** with validation log loss **1.4559**. Fresh weights were then fitted on all **1,013 training records for 36 epochs**.

Full-training refit loss decreased from **1.5869 to 1.2497**. Loss reduction shows training progress; prediction quality must be assessed separately.

| Candidate | CV blended score | CV standard deviation |
|---|---:|---:|
| Logistic Regression / five inputs | 0.3812 | 0.0213 |
| Random Forest / five inputs | 0.2768 | 0.0254 |
| HistGradientBoosting / five inputs | 0.3224 | 0.0441 |
| Neural MLP / five inputs | **0.4243** | 0.0255 |
| Logistic Regression / without SpO2 | 0.3883 | 0.0386 |
| Random Forest / without SpO2 | 0.2715 | 0.0426 |
| HistGradientBoosting / without SpO2 | 0.3315 | 0.0364 |
| Neural MLP / without SpO2 | 0.4175 | 0.0154 |

The five-input neural network won on CV before its development-holdout results were examined.

| Development-holdout metric | Previous Logistic Regression | Neural network |
|---|---:|---:|
| Accuracy | 22.83% | 26.38% |
| Macro-F1 | 0.2005 | 0.2411 |
| Recall of levels 1–2 together | 65.31% | 65.31% |
| Exact level-1 recall | 60% | 80% |
| Under-triage rate | 32.68% | 32.68% |
| Ordinal mean absolute error | 1.2874 | 1.1378 |

The majority-class baseline has **38.58% accuracy** and **0.1114 macro-F1**. Neural accuracy remains below that baseline. The exact majority macro-F1 is recorded in the JSON report.

Level-1 recall is based on only five test records: the network classified four correctly. Its approximate 95% recall interval is **37.55–96.38%**. Combined level-1/2 recall and overall under-triage rate did not improve. These figures do not establish clinical readiness or statistically reliable superiority.

The holdout was already evaluated during earlier baseline work. This is a fixed development comparison, not new independent external validation. No stable patient identifiers are released. Generalization to Indian community care, pregnancy-specific performance, calibration and prospective validation remain unresolved.

![Training curves and development comparison](figures/ktas_neural_network_training.png)

Complete measured results and all loss curves: [KTAS_NEURAL_NETWORK_RESULTS.json](KTAS_NEURAL_NETWORK_RESULTS.json). The earlier classical baseline is retained in [KTAS_BASELINE.json](KTAS_BASELINE.json).

## Code locations

| File | Responsibility |
|---|---|
| `backend/ml/training/neural_network.py` | Neural estimator, balanced training-only sampling, isolated epoch selection, full-training refit and histories |
| `backend/ml/preprocessing/pipeline.py` | Shared numeric preprocessing; gives raw selected columns to the neural estimator so validation does not influence fitted statistics |
| `backend/ml/training/train.py` | Adds MLP to comparison, chooses by CV and saves active/standalone artifacts and reports; version 2.1.0 |
| `backend/ml/paths.py` | Standalone neural artifact name |
| `backend/ml/inference/loader.py` | Loads the network and exposes model family/architecture |
| `backend/app/schemas.py`, `backend/app/services/triage.py` | Carries and persists model family with prediction metadata |
| `src/lib/types.ts`, `src/store/backend.ts`, `src/components/KTASResult.tsx` | Preserves family metadata and displays Neural network (MLP) |
| `backend/ml/evaluation/plot_training.py` | Optional reproducible chart; matplotlib is needed only when invoked |
| `backend/tests/test_neural_network.py`, `backend/tests/test_ml.py` | Validation isolation, sampling, architecture, epoch control, reproducibility, serialization and API integration |
| `docs/KTAS_NEURAL_NETWORK_RESULTS.json` | Measured comparison copied from generated training output |

## Saved artifacts and runtime predictions

- `backend/ml/models/triage_model.joblib`: active selected pipeline, now the five-input neural network.
- `backend/ml/models/ktas_neural_network.joblib`: separately addressable trained neural artifact.
- `backend/ml/models/model_metrics.json`: active model metadata and metrics.
- `backend/ml/models/neural_network_metrics.json`: neural metadata and full training history.
- `backend/ml/models/neural_network_comparison.json`: all CV candidates and development comparison.

Artifacts and working metrics stay gitignored. Source, attributed data, exact report and chart remain in the project. The backend caches its model per process, so restart it after replacing an artifact.

Online prediction uses the existing `POST /triage/assess` route: select inputs, apply fitted imputation/scaling, make a forward pass through saved weights, and return the highest-probability original KTAS level. The response marks `model_family=NEURAL_NETWORK`. Patient requests do not train the model. Records, clinician confirmation and offline synchronization preserve this metadata.

RAKSHA workflow risk, red flags, referral actions and queue priority remain rule-based and separate from KTAS. Children aged 15 or younger, known pregnancies, unavailable/incompatible artifacts and inference errors retain fallback behavior. The neural estimate does not automatically downgrade workflow rules.

## Reproduce and verify

From `backend`:

```powershell
python -m ml.training.train --jobs 1
python -m ml.evaluation.evaluate
python -m ml.evaluation.evaluate --artifact ml/models/ktas_neural_network.joblib
python -m pytest -q
```

Optional chart regeneration, requiring matplotlib:

```powershell
python -m ml.evaluation.plot_training
```

Build the frontend from the repository root with `npm run build`. Restart the backend after training. If using Docker, train inside its backend container to match its pinned sklearn version. The earlier KTAS database migration must already be applied; this neural change stores family metadata inside the existing JSON column.

All **78 backend tests passed**. TypeScript checking and the Vite production build passed. A smoke check loaded the actual trained artifact, returned a neural KTAS prediction and preserved independent CRITICAL workflow risk. No running application database was changed.

Implementation reference: [scikit-learn 1.6.1 MLPClassifier documentation](https://scikit-learn.org/1.6/modules/generated/sklearn.neural_network.MLPClassifier.html).
