"""Verify a native boosting checkpoint in a fresh interpreter."""
import argparse
import json
import sys
from pathlib import Path

import joblib
import numpy as np

from ..data.ktas import load_dataset
from ..preprocessing.features import FEATURE_NAMES, TARGET_NAME
from ..training.accuracy_optimization import digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ["artifact", "expected", "data", "output"]:
        parser.add_argument("--" + flag, type=Path, required=True)
    parser.add_argument("--package-dir", type=Path)
    args = parser.parse_args()
    if args.package_dir:
        sys.path.insert(0, str(args.package_dir.resolve()))
    print("Loading research checkpoint", flush=True)
    artifact = joblib.load(args.artifact)
    print("Checkpoint loaded; checking stored rows", flush=True)
    with np.load(args.expected, allow_pickle=False) as expected:
        data = load_dataset(args.data).set_index("source_row").loc[expected["source_rows"]]
        assert np.array_equal(data[TARGET_NAME].to_numpy(dtype=str), expected["actual"])
        print("Checking predictions", flush=True)
        probabilities = artifact["pipeline"].predict_proba(data[FEATURE_NAMES])
        assert np.array_equal(probabilities, expected["probabilities"])
    args.output.write_text(json.dumps({"artifact_sha256": digest(args.artifact), "rows": len(data),
        "fresh_interpreter": True, "probabilities_bitwise_equal": True}, indent=2), encoding="utf-8")
    print("Fresh-process checkpoint verification passed.")


if __name__ == "__main__":
    main()
