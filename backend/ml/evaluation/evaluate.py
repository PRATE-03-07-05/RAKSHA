"""Inspect the saved KTAS held-out metrics or evaluate a separate KTAS CSV."""
import argparse
import json
from pathlib import Path
import joblib
from ..data.ktas import load_dataset
from ..paths import ARTIFACT_PATH
from ..preprocessing.features import SCHEMA_VERSION, TARGET_NAME
from ..training.train import evaluate_pipeline


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path)
    parser.add_argument("--artifact", type=Path, default=ARTIFACT_PATH)
    args = parser.parse_args()
    if not args.artifact.exists():
        parser.error("No artifact; run python -m ml.training.train first")
    artifact = joblib.load(args.artifact)
    if artifact.get("schema_version") != SCHEMA_VERSION:
        parser.error("Incompatible model schema; retrain the native KTAS model")
    print(f"[eval] {artifact['model_name']}@{artifact['model_version']}")
    if args.data is None:
        print("[eval] stored held-out metrics:")
        metrics = artifact["test_metrics"]
    else:
        df = load_dataset(args.data, require_all_classes=False)
        metrics = evaluate_pipeline(artifact["pipeline"], df[artifact["feature_names"]],
                                    df[TARGET_NAME].to_numpy())
        print("[eval] supplied CSV; independence from training data must be checked separately")
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
