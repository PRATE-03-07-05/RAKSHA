"""Training-only OOF fusion; learned blend/stacking never see evaluation labels."""
import hashlib

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from sklearn.linear_model import LogisticRegression
from threadpoolctl import threadpool_limits

from ..evaluation.metrics import accuracy_aware_score, build_metrics
from ..preprocessing.features import CLASS_NAMES, FEATURE_NAMES, TARGET_NAME
from .experiments import grouped_splits, row_groups
from .hybrid_models import make_base_model
from .ordinal_neural import OrdinalNeuralClassifier

BASE_SPECS = [
    {"id": "rich_lr", "kind": "rich_lr", "C": 3., "use_interactions": True},
    {"id": "svm", "kind": "svm", "C": 3., "gamma": "scale"},
    {"id": "extra_trees", "kind": "extra_trees", "n_estimators": 300,
     "min_samples_leaf": 3, "max_features": .8, "use_interactions": True},
    {"id": "vitals_hgb", "kind": "hgb", "max_iter": 150, "max_leaf_nodes": 15,
     "feature_names": [n for n in FEATURE_NAMES if n not in {"spo2", "chief_complaint"}],
     "missing_indicators": False, "use_interactions": True},
    {"id": "neural", "kind": "neural"},
    {"id": "ordinal_neural", "kind": "ordinal_neural"},
]
POLICIES = [{"id": "base_" + spec["id"], "kind": "single", "members": [i]}
            for i, spec in enumerate(BASE_SPECS)] + [
    {"id": "equal_vote_all", "kind": "mean", "members": list(range(6))},
    {"id": "text_kernel_neural_vote", "kind": "mean", "members": [0, 1, 4]},
    {"id": "oof_weighted_blend", "kind": "weighted"},
    {"id": "oof_stacking_c03", "kind": "stack", "C": .3},
    {"id": "oof_stacking_c3", "kind": "stack", "C": 3.},
]


def validate_tensor(values):
    values = np.asarray(values, dtype=float)
    if (values.ndim != 3 or not values.shape[0] or not values.shape[1] or values.shape[2] != 5 or not np.isfinite(values).all()
            or (values < 0).any() or not np.allclose(values.sum(axis=2), 1.)):
        raise ValueError("Expected finite normalized [rows, experts, five classes] scores")
    return values


def aligned_probabilities(model, X):
    raw = model.predict_proba(X)
    if set(str(c) for c in model.classes_) != set(CLASS_NAMES):
        raise ValueError("Each expert must retain all original five KTAS classes")
    return np.asarray(raw)[:, [list(map(str, model.classes_)).index(c) for c in CLASS_NAMES]]


def fit_blend_weights(oof, y):
    oof = validate_tensor(oof)
    targets = np.array([CLASS_NAMES.index(str(label)) for label in y])
    if len(targets) != len(oof):
        raise ValueError("OOF predictions and training labels have different row counts")
    initial = np.full(oof.shape[1], 1 / oof.shape[1])

    def loss(weights):
        probability = np.einsum("nmc,m->nc", oof, weights)
        # Fixed shrinkage discourages extreme weights on a small OOF sample.
        return (-np.log(np.clip(probability[np.arange(len(targets)), targets], 1e-12, 1.)).mean()
                + .01 * np.square(weights - initial).sum())

    result = minimize(loss, initial, method="SLSQP", bounds=[(0., 1.)] * len(initial),
        constraints=[{"type": "eq", "fun": lambda w: w.sum() - 1.}],
        options={"maxiter": 300, "ftol": 1e-10})
    valid = (result.success and np.isfinite(result.x).all()
             and (result.x >= -1e-8).all() and abs(result.x.sum() - 1.) < 1e-6)
    weights = np.maximum(result.x, 0.) if valid else initial
    weights /= weights.sum()
    return weights, {"optimizer_success": bool(result.success), "used_uniform_fallback": not valid,
                     "message": str(result.message), "training_oof_log_loss_plus_penalty": float(loss(weights))}


def meta_features(tensor):
    tensor = validate_tensor(tensor)
    return np.log(np.clip(tensor, 1e-6, 1.)).reshape(len(tensor), -1)


class FusionState:
    """Fitted on one training context's OOF matrix; prediction accepts no labels."""
    def fit(self, oof, y):
        oof = validate_tensor(oof)
        self.weights_, self.weight_diagnostics_ = fit_blend_weights(oof, y)
        self.stackers_ = {}
        for spec in POLICIES:
            if spec["kind"] == "stack":
                model = LogisticRegression(C=spec["C"], max_iter=2000, random_state=42)
                model.fit(meta_features(oof), y)
                self.stackers_[spec["id"]] = model
        return self

    def predict_proba(self, spec, tensor):
        tensor = validate_tensor(tensor)
        if spec["kind"] in {"single", "mean"}:
            result = tensor[:, spec["members"], :].mean(axis=1)
        elif spec["kind"] == "weighted":
            result = np.einsum("nmc,m->nc", tensor, self.weights_)
        elif spec["kind"] == "stack":
            result = aligned_probabilities(self.stackers_[spec["id"]], meta_features(tensor))
        else:
            raise ValueError("Unknown predeclared fusion policy")
        if not np.isfinite(result).all() or (result < -1e-10).any() or not np.allclose(result.sum(axis=1), 1.):
            raise ValueError("Fusion produced invalid class scores")
        return result

    def details(self):
        return {"blend_weights": {s["id"]: float(w) for s, w in zip(BASE_SPECS, self.weights_)},
                "blend_optimizer": self.weight_diagnostics_,
                "stacking_input": "Concatenated log scores from training-only grouped OOF experts",
                "calibration_claim": False}


def frame_key(frame, with_target):
    names = FEATURE_NAMES + ([TARGET_NAME] if with_target else [])
    values = pd.util.hash_pandas_object(frame[names].fillna("__MISSING__").astype(str), index=True)
    return hashlib.sha256(values.to_numpy().tobytes()).hexdigest()


class HybridTrainer:
    def __init__(self, seed=42, folds=3, base_specs=None):
        self.seed, self.folds = seed, folds
        self.base_specs = BASE_SPECS if base_specs is None else base_specs
        self.prediction_cache = {}

    def base_predictions(self, training, validation, retain_models=False):
        key = (frame_key(training, True), frame_key(validation, False))
        if key in self.prediction_cache and not retain_models:
            tensor, details = self.prediction_cache[key]
            return tensor.copy(), details, None
        scores, details, models = [], [], []
        for spec in self.base_specs:
            print(f"[experts] {spec['id']}: fit {len(training)}, predict {len(validation)}", flush=True)
            model = (OrdinalNeuralClassifier(random_state=self.seed) if spec["kind"] == "ordinal_neural"
                     else make_base_model(spec, self.seed))
            with threadpool_limits(limits=1):
                model.fit(training[FEATURE_NAMES], training[TARGET_NAME].to_numpy())
                scores.append(aligned_probabilities(model, validation[FEATURE_NAMES]))
            details.append({"spec": spec, "training": model.training_details()})
            if retain_models:
                models.append(model)
        tensor = validate_tensor(np.stack(scores, axis=1))
        self.prediction_cache[key] = (tensor.copy(), details)
        return tensor, details, models if retain_models else None

    def crossfit(self, training, seed):
        tensor = np.zeros((len(training), len(self.base_specs), 5))
        seen = np.zeros(len(training), dtype=int)
        folds = []
        for number, (fit_idx, held_idx) in enumerate(grouped_splits(training, self.folds, seed), 1):
            fitted, held = training.iloc[fit_idx], training.iloc[held_idx]
            overlap = len(set(row_groups(fitted)) & set(row_groups(held)))
            if overlap:
                raise ValueError("An expert OOF split contains shared input groups")
            tensor[held_idx], _, _ = self.base_predictions(fitted, held)
            seen[held_idx] += 1
            folds.append({"fold": number, "fit_rows": len(fitted), "held_rows": len(held), "group_overlap": overlap})
        if not np.all(seen == 1):
            raise ValueError("Each meta-training row needs exactly one withheld expert prediction")
        return validate_tensor(tensor), folds

    def evaluate_policies(self, training, validation, seed, retain_models=False):
        # Validation data and labels never enter crossfit, blend fitting, or meta fitting.
        oof, folds = self.crossfit(training, seed)
        with threadpool_limits(limits=1):
            state = FusionState().fit(oof, training[TARGET_NAME].to_numpy())
        tensor, details, models = self.base_predictions(training, validation, retain_models)
        results = []
        for spec in POLICIES:
            proba = state.predict_proba(spec, tensor)
            predicted = np.asarray(CLASS_NAMES)[proba.argmax(axis=1)]
            metrics = build_metrics(validation[TARGET_NAME].to_numpy(), predicted, CLASS_NAMES, proba)
            results.append({"spec": spec, "metrics": metrics, "predicted": predicted.tolist(),
                            "probabilities": proba})
        return results, state, {"expert_oof_folds": folds, "fusion": state.details(), "experts": details}, models

    def compare(self, training, seed, label):
        probabilities = {s["id"]: np.zeros((len(training), 5)) for s in POLICIES}
        audits = []
        for number, (fit_idx, val_idx) in enumerate(grouped_splits(training, self.folds, seed), 1):
            fitted, held = training.iloc[fit_idx], training.iloc[val_idx]
            overlap = len(set(row_groups(fitted)) & set(row_groups(held)))
            if overlap:
                raise ValueError("Selection fold shares input groups")
            results, _, audit, _ = self.evaluate_policies(fitted, held, seed + 1000 + number)
            for row in results:
                probabilities[row["spec"]["id"]][val_idx] = row["probabilities"]
            audits.append({"selection_fold": number, "fit_rows": len(fitted), "validation_rows": len(held),
                           "group_overlap": overlap, "meta_training": audit["expert_oof_folds"]})
            print(f"[{label}] selection fold {number}/{self.folds} complete", flush=True)
        ranking = []
        for spec in POLICIES:
            proba = probabilities[spec["id"]]
            predicted = np.asarray(CLASS_NAMES)[proba.argmax(axis=1)]
            metrics = build_metrics(training[TARGET_NAME].to_numpy(), predicted, CLASS_NAMES, proba)
            score = float(accuracy_aware_score(training[TARGET_NAME].to_numpy(), predicted))
            ranking.append({"spec": spec, "metrics": metrics, "selection_score": score})
            print(f"[{label}] {spec['id']}: accuracy={metrics['accuracy']:.4f}, objective={score:.4f}", flush=True)
        ranking.sort(key=lambda row: (-row["selection_score"], row["spec"]["id"]))
        return ranking, audits


class FittedHybridPredictor:
    """Research serialization wrapper; never fits during inference."""
    def __init__(self, models, state, policy):
        self.models, self.state, self.policy = models, state, policy
        self.classes_ = np.asarray(CLASS_NAMES)

    def predict_proba(self, X):
        with threadpool_limits(limits=1):
            tensor = np.stack([aligned_probabilities(model, X) for model in self.models], axis=1)
        return self.state.predict_proba(self.policy, tensor)

    def predict(self, X):
        return self.classes_[self.predict_proba(X).argmax(axis=1)]
