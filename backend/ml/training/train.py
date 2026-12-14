"""Run staged KTAS improvements, tuning and nested evaluation."""
import argparse
from pathlib import Path
import numpy as np
from ..paths import DEFAULT_KTAS_CSV, MODELS_DIR
from ..preprocessing.features import CLASS_NAMES
from ..evaluation.metrics import build_metrics

MODEL_VERSION = "3.0.0"


def evaluate_pipeline(pipe, X, y):
    classes = list(pipe.named_steps["clf"].classes_)
    raw = pipe.predict_proba(X)
    probabilities = np.zeros((len(X), len(CLASS_NAMES)))
    for i, cls in enumerate(classes):
        probabilities[:, CLASS_NAMES.index(cls)] = raw[:, i]
    return build_metrics(y, pipe.predict(X), CLASS_NAMES, probabilities)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DEFAULT_KTAS_CSV)
    parser.add_argument("--output-dir", type=Path, default=MODELS_DIR)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--test-size", type=float, default=.2)
    parser.add_argument("--cv-folds", type=int, default=3)
    parser.add_argument("--outer-folds", type=int, default=3)
    parser.add_argument("--jobs", type=int, default=1)
    args = parser.parse_args()
    if not 0 < args.test_size < 1 or min(args.cv_folds, args.outer_folds) < 2:
        parser.error("test-size must be between 0 and 1; fold counts must be >=2")
    from .experiments import run
    run(args)


if __name__ == "__main__":
    main()
