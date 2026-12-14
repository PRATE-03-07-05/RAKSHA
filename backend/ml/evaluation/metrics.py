"""Native five-level KTAS metrics. Lower numbers indicate higher urgency."""
import numpy as np
from sklearn.metrics import (accuracy_score, cohen_kappa_score, confusion_matrix,
                             f1_score, log_loss, precision_recall_fscore_support)

URGENT_CLASSES = {"1", "2"}


def accuracy_aware_score(y_true, y_pred):
    """Predeclared research objective; does not determine clinical workflow."""
    return (0.4 * f1_score(y_true, y_pred, labels=["1", "2", "3", "4", "5"],
                           average="macro", zero_division=0)
            + 0.3 * accuracy_score(y_true, y_pred) + 0.3 * urgent_recall(y_true, y_pred))


def urgent_recall(y_true, y_pred) -> float:
    actual = np.isin(y_true, list(URGENT_CLASSES))
    predicted = np.isin(y_pred, list(URGENT_CLASSES))
    return float((actual & predicted).sum() / actual.sum()) if actual.any() else 0.0


def blended_selection_score(y_true, y_pred) -> float:
    return (0.6 * f1_score(y_true, y_pred, labels=["1", "2", "3", "4", "5"],
                           average="macro", zero_division=0)
            + 0.4 * urgent_recall(y_true, y_pred))


def _wilson(successes, count):
    if not count:
        return None
    p, z = successes / count, 1.96
    center = (p + z*z/(2*count)) / (1 + z*z/count)
    half = z * np.sqrt(p*(1-p)/count + z*z/(4*count*count)) / (1 + z*z/count)
    return [round(float(center-half), 4), round(float(center+half), 4)]


def build_metrics(y_true, y_pred, classes, probabilities=None) -> dict:
    actual, predicted = np.asarray(y_true), np.asarray(y_pred)
    precision, recall, f1, support = precision_recall_fscore_support(
        actual, predicted, labels=classes, zero_division=0)
    actual_n, predicted_n = actual.astype(int), predicted.astype(int)
    per_class = {}
    for i, cls in enumerate(classes):
        correct = int(((actual == cls) & (predicted == cls)).sum())
        per_class[cls] = {"precision": round(float(precision[i]), 4),
                          "recall": round(float(recall[i]), 4),
                          "recall_95_ci": _wilson(correct, int(support[i])),
                          "f1": round(float(f1[i]), 4), "support": int(support[i])}
    result = {
        "accuracy": round(float(accuracy_score(actual, predicted)), 4),
        "macro_f1": round(float(f1_score(actual, predicted, labels=classes,
                                         average="macro", zero_division=0)), 4),
        "urgent_recall_levels_1_2": round(urgent_recall(actual, predicted), 4),
        "balanced_accuracy": round(float(recall.mean()), 4),
        "prediction_counts": {cls: int((predicted == cls).sum()) for cls in classes},
        "urgent_precision_levels_1_2": round(float(((np.isin(actual, ["1", "2"])) & (np.isin(predicted, ["1", "2"]))).sum()
            / max(1, np.isin(predicted, ["1", "2"]).sum())), 4),
        "undertriage_rate": round(float((predicted_n > actual_n).mean()), 4),
        "ordinal_mae": round(float(np.abs(predicted_n-actual_n).mean()), 4),
        "quadratic_weighted_kappa": round(float(cohen_kappa_score(
            actual, predicted, labels=classes, weights="quadratic")), 4),
        "per_class": per_class,
        "confusion_matrix": {"labels": classes,
                             "matrix": confusion_matrix(actual, predicted, labels=classes).tolist()},
    }
    if probabilities is not None:
        one_hot = np.array([[int(c == y) for c in classes] for y in actual])
        result["multiclass_brier_score"] = round(float(np.square(probabilities-one_hot).sum(axis=1).mean()), 4)
        result["log_loss"] = round(float(log_loss(actual, probabilities, labels=classes)), 4)
        result["probabilities_calibrated"] = False
    return result
