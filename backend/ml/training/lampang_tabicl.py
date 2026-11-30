"""Evaluate a local pretrained TabICL transformer on the frozen Lampang split."""
import argparse
import json
import sys
import time
from importlib.metadata import version
from pathlib import Path

import joblib
import numpy as np
from sklearn.model_selection import train_test_split

from ..data.prepare_lampang import CLASSES, FEATURE_SETS, TARGET, digest
from .accuracy_optimization import active_hashes
from .lampang_benchmark import dump, metrics, read_partition, scaled
from .lampang_models import apply_policy, reviewed


FIELDS = FEATURE_SETS["workflow"]
CHECKPOINT_SHA = "bdc7dbd5e4ff21f8f0456fcf90c6b7cdf72dbea960f2d05b19bec19f9b3d4ed0"
SEED = 20261112
SPECS = [
    {"id": "tabicl_raw_8192", "context_rows": 8192, "derived": False},
    {"id": "tabicl_derived_16384", "context_rows": 16384, "derived": True},
    {"id": "tabicl_raw_full", "context_rows": None, "derived": False},
]


def features(data, derived):
    frame = reviewed(data[FIELDS], "workflow")
    return frame if derived else frame[FIELDS]


def make_classifier(spec, train, checkpoint, device):
    from tabicl import TabICLClassifier

    if spec["context_rows"] is not None:
        train, _ = train_test_split(train, train_size=spec["context_rows"], stratify=train[TARGET], random_state=SEED)
    model = TabICLClassifier(model_path=checkpoint, allow_auto_download=False, device=device,
        n_estimators=2, batch_size=1, kv_cache="repr", use_fa3=False, use_amp=device == "cuda",
        n_jobs=8, random_state=SEED)
    return model.fit(features(train, spec["derived"]), train[TARGET].to_numpy())


def predict(model, spec, frame):
    columns = list(model.classes_)
    if set(columns) != set(CLASSES):
        raise ValueError("The context must contain all five native ESI labels")
    X = features(frame, spec["derived"])
    batches = []
    for start in range(0, len(X), 2048):
        batch = model.predict_proba(X.iloc[start:start+2048])[:, [columns.index(c) for c in CLASSES]]
        batches.append(np.asarray(batch, dtype=float))
        print(f"[predict] {spec['id']}: {min(start+2048, len(X)):,}/{len(X):,}", flush=True)
    p = np.concatenate(batches)
    if p.shape != (len(X), 5) or not np.isfinite(p).all() or (p < 0).any() or (p.sum(1) <= 0).any():
        raise ValueError("Invalid native ESI probabilities")
    return p / p.sum(axis=1, keepdims=True)


def fit_and_predict(spec, train, query, checkpoint, device):
    import torch

    try:
        print(f"[context] {spec['id']} using {spec['context_rows'] or len(train):,} labeled examples", flush=True)
        model = make_classifier(spec, train, checkpoint, device)
        return predict(model, spec, query)
    finally:
        if device == "cuda":
            torch.cuda.empty_cache()


def run(args):
    import torch

    root = Path(__file__).resolve().parents[3]
    data, base, output = args.input_dir.resolve(), args.baseline_dir.resolve(), args.output_dir.resolve()
    checkpoint = args.checkpoint.resolve()
    if not output.is_relative_to(root / "output/datasets") or output in {data, base}:
        raise ValueError("Use a separate research output directory")
    if (output / "results.json").exists() or digest(checkpoint) != CHECKPOINT_SHA:
        raise ValueError("Use a new output directory and the verified pretrained checkpoint")
    if args.device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("CUDA is unavailable in this environment")
    if args.package_dir:
        sys.path.insert(0, str(args.package_dir.resolve()))
    profile = json.loads((data / "import_profile.json").read_text(encoding="utf-8"))
    artifact_path = base / "selected_esi_research.joblib"
    incumbent = joblib.load(artifact_path)
    base_protocol = json.loads((base / "protocol.json").read_text(encoding="utf-8"))
    if incumbent["data_sha256"] != profile["native_csv_sha256"] or base_protocol["partitions"] != profile["partitions"]:
        raise ValueError("Incumbent uses different source data or partitions")
    specs = SPECS if args.device == "cuda" else SPECS[:1]
    protocol = {"seed": SEED, "specs": specs, "partitions": profile["partitions"], "device": args.device,
        "checkpoint_sha256": CHECKPOINT_SHA, "incumbent_sha256": digest(artifact_path), "active": active_hashes(),
        "tabicl_version": version("tabicl"), "torch_version": str(torch.__version__),
        "selection": "Highest validation exact accuracy, then macro-F1, then urgent recall. Contexts fitted only on train.",
        "weights": [.10, .25, .50, .75, 1.], "test_previously_reported": True}
    output.mkdir(parents=True, exist_ok=True)
    protocol_path = output / "protocol.json"
    if protocol_path.exists() and json.loads(protocol_path.read_text(encoding="utf-8")) != protocol:
        raise ValueError("Protocol changed; use a new directory")
    dump(protocol_path, protocol)
    train = read_partition(data, "train", profile)
    validation = read_partition(data, "validation", profile)
    if set(train.input_group) & set(validation.input_group):
        raise ValueError("Training and validation groups overlap")
    policy = incumbent["selected_policy"]
    validation_members = {}
    for name in policy["members"]:
        with np.load(base / "candidates" / f"{name}.npz") as saved:
            validation_members[name] = saved["probabilities"]
    val_base = scaled(apply_policy(policy, validation_members), incumbent["temperature"])
    candidates = []
    failed = []
    for spec in specs:
        cached = output / f"validation_{spec['id']}.npz"
        started = time.perf_counter()
        try:
            if cached.exists():
                with np.load(cached) as saved:
                    p = saved["probabilities"]
            else:
                p = fit_and_predict(spec, train, validation, checkpoint, args.device)
                np.savez_compressed(cached, probabilities=p)
        except torch.cuda.OutOfMemoryError:
            failed.append({"spec": spec, "reason": "GPU out of memory"})
            print(f"[skipped] {spec['id']}: GPU out of memory", flush=True)
            continue
        for weight in protocol["weights"]:
            scores = metrics(validation[TARGET], weight*p + (1-weight)*val_base)
            candidates.append({"spec": spec, "tabicl_weight": weight, "validation": scores})
        print(f"[validation] {spec['id']}: {candidates[-1]['validation']['accuracy']:.2%}; "
              f"{time.perf_counter()-started:.1f}s", flush=True)
    if not candidates:
        raise RuntimeError("No transformer context completed")
    candidates.sort(key=lambda row: tuple(-row["validation"][k] for k in ("accuracy", "macro_f1", "high_acuity_recall")))
    best = candidates[0]
    solo = next(row for row in candidates if row["tabicl_weight"] == 1.)
    selection = {"candidate": best, "standalone": solo, "validation_incumbent": metrics(validation[TARGET], val_base),
                 "validation_trials": candidates, "failed": failed}
    dump(output / "selection_before_test.json", selection)
    print(f"[freeze] {best['spec']['id']} weight {best['tabicl_weight']:.0%}: "
          f"{best['validation']['accuracy']:.2%} validation", flush=True)

    test = read_partition(data, "test", profile)
    if set(test.input_group) & (set(train.input_group) | set(validation.input_group)):
        raise ValueError("Test groups overlap with development groups")
    test_base = incumbent["pipeline"].predict_proba(test[FIELDS])
    test_transformer = {}
    for row in (best, solo):
        spec = row["spec"]
        if spec["id"] not in test_transformer:
            test_transformer[spec["id"]] = fit_and_predict(spec, train, test, checkpoint, args.device)
    weight = best["tabicl_weight"]
    test_best = weight*test_transformer[best["spec"]["id"]] + (1-weight)*test_base
    test_solo = test_transformer[solo["spec"]["id"]]
    if active_hashes() != protocol["active"] or digest(artifact_path) != protocol["incumbent_sha256"]:
        raise AssertionError("An existing artifact changed during the experiment")
    results = {"selection": selection, "incumbent": metrics(test[TARGET], test_base),
        "candidate": metrics(test[TARGET], test_best), "standalone": metrics(test[TARGET], test_solo),
        "test_previously_reported": True, "research_only": True, "active_artifacts_verified": True}
    np.savez_compressed(output / "test_probabilities.npz", incumbent=test_base, candidate=test_best, standalone=test_solo)
    dump(output / "results.json", results)
    for name in ("incumbent", "candidate", "standalone"):
        print(f"[test] {name}: {results[name]['accuracy']:.2%}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, default=Path("../output/datasets/lampang_native_v1"))
    parser.add_argument("--baseline-dir", type=Path, default=Path("../output/datasets/lampang_refinement_v2"))
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--package-dir", type=Path)
    parser.add_argument("--device", choices=["cuda", "cpu"], default="cuda")
    run(parser.parse_args())


if __name__ == "__main__":
    main()
