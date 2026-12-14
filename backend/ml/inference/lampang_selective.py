"""Local Lampang ESI research estimates with a validation-selected review cutoff."""
import argparse
import json
import math
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from ..data.prepare_lampang import BOUNDS, CLASSES, FEATURE_SETS, TARGET, digest
from ..training.lampang_benchmark import dump, read_partition
from ..training.lampang_boundary import combine, gate
from ..training.lampang_tabicl import CHECKPOINT_SHA, make_classifier, predict


FIELDS = FEATURE_SETS["workflow"]
POLICY = "maximize_exact"
ROOT = Path(__file__).resolve().parents[3]


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def decisions(case_ids, probabilities, cutoff):
    p = np.asarray(probabilities, dtype=float)
    if (p.shape != (len(case_ids), len(CLASSES)) or not np.isfinite(p).all()
            or (p < 0).any() or not np.allclose(p.sum(1), 1) or not 0 < cutoff <= 1):
        raise ValueError("Invalid probabilities or confidence cutoff")
    rows = []
    for case_id, values in zip(case_ids, p):
        index = int(values.argmax())
        confidence = float(values[index])
        if confidence >= cutoff:
            rows.append({"case_id": case_id, "status": "RESEARCH_ESTIMATE", "esi": CLASSES[index],
                         "confidence": confidence})
        else:
            rows.append(review(case_id, "BELOW_CONFIDENCE_CUTOFF", confidence))
    return rows


def review(case_id, reason, confidence=None):
    return {"case_id": case_id, "status": "CLINICIAN_REVIEW", "esi": None,
            "reason": reason, "confidence": confidence}


def validate_intake(record, categories):
    if any(field not in record for field in FIELDS):
        return None, "MISSING_INTAKE_FIELDS"
    values = {}
    for field in FIELDS:
        value = record[field]
        if field in BOUNDS:
            if value is None and field in {"systolic", "diastolic"}:
                values[field] = None
                continue
            low, high = BOUNDS[field]
            if field == "age":
                low = 16
            if (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not low <= value <= high or not math.isfinite(value)):
                return None, "UNSUPPORTED_MEASUREMENT"
            values[field] = value
        else:
            if field == "complaint_code" and type(value) is int:
                value = str(value)
            if not isinstance(value, str) or value.strip().lower() not in categories[field]:
                return None, "UNSUPPORTED_INTAKE_CATEGORY"
            values[field] = value.strip().lower()
    systolic, diastolic = values["systolic"], values["diastolic"]
    if (systolic is None) != (diastolic is None) or (systolic is not None and systolic < diastolic):
        return None, "INVALID_BLOOD_PRESSURE_PAIR"
    return values, None


class SelectiveLampang:
    """Recreate the frozen Lampang model and use the same cutoff on each case."""

    def __init__(self, device="cuda"):
        sys.path.insert(0, str(ROOT / "output/dataset_readers"))
        folders = ROOT / "output/datasets"
        self.data = folders / "lampang_native_v1"
        v2 = folders / "lampang_refinement_v2/selected_esi_research.joblib"
        v3 = folders / "lampang_tabicl_v3"
        self.boundary = folders / "lampang_boundary_v7"
        checkpoint = ROOT / "output/tabicl_checkpoints/tabicl-classifier-v2-20260212.ckpt"
        self.profile = load_json(self.data / "import_profile.json")
        self.report = load_json(self.boundary / "results.json")
        selection = load_json(v3 / "selection_before_test.json")["candidate"]
        protocol = load_json(v3 / "protocol.json")
        if (digest(checkpoint) != CHECKPOINT_SHA or digest(v2) != protocol["incumbent_sha256"]
                or protocol["partitions"] != self.profile["partitions"]):
            raise ValueError("The saved model and training context must match the benchmark")
        self.recipe = joblib.load(self.boundary / "candidate_recipe.joblib")
        if (self.recipe["target_name"] != TARGET or not self.recipe["research_only"]
                or self.recipe["selection_sha256"] != digest(self.boundary / "selection_before_test.json")):
            raise ValueError("The boundary model does not match its frozen selection")
        self.cutoff = self.report["confidence_review"][POLICY]["threshold"]
        self.base = joblib.load(v2)["pipeline"]
        self.spec, self.weight = selection["spec"], selection["tabicl_weight"]
        self.train = read_partition(self.data, "train", self.profile)
        self.categories = {field: set(self.train[field]) for field in FIELDS if field not in BOUNDS}
        self.checkpoint, self.device = checkpoint, device
        self.transformer = None

    def probabilities(self, frame):
        if self.transformer is None:
            self.transformer = make_classifier(self.spec, self.train, self.checkpoint, self.device)
        context = predict(self.transformer, self.spec, frame)
        base = self.weight*context + (1-self.weight)*self.base.predict_proba(frame[FIELDS])
        policies = self.recipe["policies"][POLICY]
        corrections = {}
        for policy in policies:
            pair = tuple(policy["pair"])
            mask = gate(base, pair, policy["margin"])
            conditional = np.zeros(len(frame))
            if mask.any():
                model = self.recipe["models"][pair, tuple(policy["spec"])]
                conditional[mask] = model.predict(frame.iloc[mask])
            corrections[pair] = conditional
        return combine(base, policies, corrections)

    def assess(self, records):
        if not isinstance(records, list) or any(not isinstance(record, dict) for record in records):
            raise ValueError("Input must be a JSON array of intake records")
        case_ids = [record.get("case_id") for record in records]
        if any(not isinstance(key, str) or not key.strip() for key in case_ids) or len(set(case_ids)) != len(case_ids):
            raise ValueError("Each intake record needs a unique nonempty case_id string")
        rows, supported, positions = [None]*len(records), [], []
        for index, (key, record) in enumerate(zip(case_ids, records)):
            values, reason = validate_intake(record, self.categories)
            if reason is not None:
                rows[index] = review(key, reason)
            else:
                supported.append(values)
                positions.append(index)
        if positions:
            p = self.probabilities(pd.DataFrame(supported, columns=FIELDS))
            for index, decision in zip(positions, decisions([case_ids[i] for i in positions], p, self.cutoff)):
                rows[index] = decision
        return rows

    def evaluate(self):
        test = read_partition(self.data, "test", self.profile)
        records = test[["encounter_id", *FIELDS]].rename(columns={"encounter_id": "case_id"})
        rows = self.assess(json.loads(records.to_json(orient="records")))
        with np.load(self.boundary / "test_probabilities.npz") as saved:
            reference = decisions(records.case_id, saved[POLICY], self.cutoff)
        if [(r["status"], r["esi"]) for r in rows] != [(r["status"], r["esi"]) for r in reference]:
            raise AssertionError("Local predictions differ from the frozen research decisions")
        pairs = [(r["esi"], int(y)) for r, y in zip(rows, test[TARGET]) if r["esi"] is not None]
        summary = {"test_cases": len(rows), "accepted": len(pairs), "review": len(rows)-len(pairs),
                   "accepted_accuracy": sum(estimate == label for estimate, label in pairs)/len(pairs),
                   "accepted_coverage": len(pairs)/len(rows),
                   "accepted_urgent_missed": sum(label <= 2 and estimate > 2 for estimate, label in pairs),
                   "full_cohort_exact_accuracy_before_deferral": self.report["test"][POLICY]["accuracy"],
                   "previously_evaluated_single_hospital_split": True}
        return rows, summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--input", type=Path, help="JSON array of native Lampang intake records")
    source.add_argument("--evaluate", action="store_true", help="Replay the frozen test cohort")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--device", choices=["cuda", "cpu"], default="cuda")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new output file")
    mode = SelectiveLampang(args.device)
    if args.evaluate:
        rows, summary = mode.evaluate()
    else:
        rows = mode.assess(load_json(args.input))
        accepted = sum(row["esi"] is not None for row in rows)
        summary = {"cases": len(rows), "accepted": accepted, "review": len(rows)-accepted}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    dump(args.output, {"research_only": True, "label_scale": "ESI", "confidence_cutoff": mode.cutoff,
                       "summary": summary, "decisions": rows})
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
