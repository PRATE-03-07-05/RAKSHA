"""Report the alternative KTAS learning approaches and their practical limits."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

NAMES = {
    "spline_c03": "Additive splines, C=0.3", "spline_c3": "Additive splines, C=3",
    "neighbours_k7_text60": "Mixed neighbours, k=7, text=60%",
    "neighbours_k21_text60": "Mixed neighbours, k=21, text=60%",
    "neighbours_k21_text85": "Mixed neighbours, k=21, text=85%",
    "hierarchical_original": "Urgent-first hierarchy", "hierarchical_balanced_gate": "Balanced urgent-first hierarchy",
    "bayes_text05": "Binned/text Bayes, text weight 0.5", "bayes_text15": "Binned/text Bayes, text weight 1.5",
    "rich_linear_control": "Rich linear control", "neural_control": "Neural control",
    "spline_neighbours_mean": "Spline + neighbours mean", "spline_hierarchy_bayes_mean": "Spline + hierarchy + Bayes mean",
    "spline_neural_mean": "Spline + neural mean"}


def render(source, docs):
    result = json.loads(Path(source).read_text(encoding="utf-8"))
    docs = Path(docs)
    docs.mkdir(parents=True, exist_ok=True)
    (docs / "KTAS_ALTERNATIVE_RESULTS.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    pct = lambda x: f"{100*x:.2f}%"
    selected = next(r for r in result["development_results"] if r["policy"] == result["selected_policy"])
    best = max(result["development_results"], key=lambda r: r["metrics"]["accuracy_exact"])
    nested = result["nested_evaluation"]["metrics"]
    chosen = selected["metrics"]
    lines = ["# Different KTAS learning approaches", "", "Completed 9 November 2026.", "",
        "**Outcome:** four new learning families, eleven base configurations and fourteen fixed policies were trained and evaluated. "
        f"The strongest observed development result was **{pct(best['metrics']['accuracy_exact'])}**, from `{best['policy']['id']}`. "
        f"The training-selected `{selected['policy']['id']}` scored **{pct(chosen['accuracy_exact'])}**. "
        f"Complete nested selection scored **{pct(nested['accuracy_exact'])}**. The 95% exact-accuracy goal remains unmet.", "",
        "## What changed in the models", "",
        "1. **Smooth additive models.** Cubic [spline bases](https://scikit-learn.org/stable/modules/generated/sklearn.preprocessing.SplineTransformer.html) "
        "allow each vital sign to have a nonlinear relationship with urgency. Five uniformly spaced knots per supported numeric field, "
        "constant extrapolation, categorical intake fields and learned complaint word/bigram/character features feed regularized multinomial logistic regression. "
        "Shock index and BP-derived arithmetic terms get separate four-knot bases. C=0.3 and C=3 compare stronger/weaker regularization. "
        "Training medians impute missing values inside each partition; variable missingness flags stay explicit.", "",
        "2. **Case-based prediction.** A custom mixed distance compares each new case with training intake records. "
        "Observed numeric differences use training-only interquartile ranges and are capped at one; categorical mismatches use shared known fields. "
        "Unobserved pairs do not become normal values. Character-TF-IDF cosine distance adds complaint similarity when both complaints exist. "
        "A 0.1 overlap penalty discourages low-overlap matches. Seven or 21 neighbours contribute exponentially weighted votes "
        "(temperature 0.15), plus a small training-prior smoothing term. Text weights 0.60/0.85 are fixed candidates. "
        "This is custom case retrieval, not the missing-value-unsupported default sklearn KNN metric.", "",
        "3. **Urgent-first hierarchy.** One logistic head estimates the probability of KTAS 1/2 versus 3/4/5; "
        "a second distinguishes 1 from 2; a third distinguishes 3, 4 and 5. The shared spline/text representation is fitted only on training inputs. "
        "Final probabilities multiply branch mass by within-branch probabilities and still predict one of the original five levels. "
        "A second candidate balances only the urgent/nonurgent gate. The gate does not redefine RAKSHA workflow risk or use a manually selected clinical threshold.", "",
        "4. **Generative vital/text classification.** [Categorical Naive Bayes](https://scikit-learn.org/stable/modules/generated/sklearn.naive_bayes.CategoricalNB.html) "
        "models up to eight training-quantile bins per supported vital, a separate missing-value bin and categorical intake states. "
        "Multinomial Naive Bayes models learned complaint unigram/bigram counts. Their log probabilities combine with text weights 0.5 or 1.5; "
        "the text class prior is subtracted so it is counted once. Laplace smoothing is one. These independence assumptions differ from discriminative neural/tree models.", "",
        "**Training-support masks:** spline and neighbour models ignore numeric fields that never vary in their training partition; "
        "spline missingness flags also require training variation. A newly present measurement at the held hospital therefore cannot activate "
        "an unlearned spline for a previously absent field. Bayes binning also skips unsupported numeric fields. "
        "This is a design safeguard; no separate ablation establishes how much it contributes to the measured scores.", "",
        "The existing rich linear and grouped-stopping tanh neural models provide controls. Three additional policies use fixed probability means: "
        "spline/neighbours, spline/hierarchy/Bayes, and spline/neural. No test-derived weights or new model dependencies were added.", "",
        "## Data and evaluation", "",
        "Data remains the 1,267 original [Moon et al. expert-KTAS records](https://doi.org/10.1371/journal.pone.0216972), CC BY 4.0. "
        "Inputs remain the eleven reviewed intake fields; target is original `ktas_expert` 1-5. Outcomes, site IDs, source rows and other triage scales "
        "are excluded from prediction. No synthetic patients, label changes or selective exclusion of hard evaluated cases are used.", "",
        f"The reused development split has {result['protocol']['development_rows']} rows; training has {result['protocol']['training_rows']} rows "
        f"after purging {result['protocol']['purged']} overlapping input signatures. "
        "Three grouped training folds select by exact accuracy, with macro-F1 and urgent recall breaking ties. "
        "That choice is recorded before development scoring. Complete model selection repeats in three outer grouped folds. "
        "Hospital checks select and fit using only the other hospital. Identical intake signatures stay together, but no stable patient IDs are available; "
        "this does not prove patient independence. All these source records/holdouts have been inspected before, so even nested results are exploratory reuse.", "",
        "## Development results", "",
        "| Approach | Accuracy | Macro-F1 | KTAS 1/2 recall | Less-urgent predictions |",
        "|---|---:|---:|---:|---:|"]
    for row in sorted(result["development_results"], key=lambda r: -r["metrics"]["accuracy_exact"]):
        m = row["metrics"]
        label = NAMES[row["policy"]["id"]] + (" (CV selected)" if row["policy"] == result["selected_policy"] else "")
        lines.append(f"| {label} | {pct(m['accuracy_exact'])} | {m['macro_f1']:.4f} | {pct(m['urgent_recall_levels_1_2'])} | {pct(m['undertriage_rate'])} |")
    lines += ["", f"The selected hierarchy got {chosen['correct']}/{chosen['rows']} correct; "
        f"95% would require at least {result['95_percent_target']['development_required_correct']}/{chosen['rows']}. "
        f"Its full-training accuracy was {pct(result['selected_training_metrics']['accuracy_exact'])}. "
        "The highest development result is descriptive; it did not replace the training-only selection.", "",
        "## Nested and hospital results", "",
        f"Complete nested selection got **{nested['correct']}/{nested['rows']} correct ({pct(nested['accuracy_exact'])})**, "
        f"with macro-F1 {nested['macro_f1']:.4f}, urgent recall {pct(nested['urgent_recall_levels_1_2'])} "
        f"and less-urgent prediction rate {pct(nested['undertriage_rate'])}.", "",
        "| Outer fold | Inner-selected policy | Accuracy | Urgent recall |",
        "|---|---|---:|---:|"]
    for row in result["nested_evaluation"]["folds"]:
        m = row["metrics"]
        lines.append(f"| {row['fold']} | {NAMES[row['selected_policy']['id']]} | {pct(m['accuracy_exact'])} | {pct(m['urgent_recall_levels_1_2'])} |")
    lines += ["", "| Held-out hospital | Source-only selected policy | Accuracy | Urgent recall | Less-urgent predictions |",
              "|---|---|---:|---:|---:|"]
    for row in result["hospital_evaluation"]:
        m = row["metrics"]
        lines.append(f"| {row['held_site']} | {NAMES[row['selected_policy']['id']]} | {pct(m['accuracy_exact'])} | {pct(m['urgent_recall_levels_1_2'])} | {pct(m['undertriage_rate'])} |")
    previous_path = docs / "KTAS_BOOSTING_RESULTS.json"
    if previous_path.exists():
        previous = json.loads(previous_path.read_text(encoding="utf-8"))
        old_nested = previous["nested_evaluation"]["metrics"]
        difference = nested["correct"] - old_nested["correct"]
        lines += ["", f"The previous XGBoost/neural procedure scored {old_nested['correct']}/{old_nested['rows']} "
            f"({pct(old_nested['accuracy_exact'])}) on the same grouped outer evaluation. "
            f"This round changes that total by **{difference} correct prediction(s)**. "
            "That small difference does not establish a meaningful accuracy gain. "
            f"Nested urgent recall changed from {pct(old_nested['urgent_recall_levels_1_2'])} to {pct(nested['urgent_recall_levels_1_2'])}. "
            "The previous highest development accuracy, 73.62%, remains higher than this round's best. "
            "Repeated choices based on these results can overfit the research process itself."]
    lines += ["", "![Alternative-method comparison](figures/ktas_alternatives.png)", "",
        "## Practical conclusion", "",
        "The new methods show tradeoffs rather than a route to 95%. Balancing the hierarchy's gate matches the neural control's development urgent recall "
        "but reduces exact accuracy; nearest-neighbour and Bayes configurations score lower; spline/neural averaging improves development accuracy over "
        "the neural control while reducing its urgent recall. Cross-hospital results remain too weak to justify promoting these models. "
        "No theoretical maximum accuracy is claimed. Current evidence does not demonstrate 95% performance, and further searches on the same records "
        "cannot establish independent patient performance. New expert-labelled intake records with complaint/context information and a locked patient/site test "
        "remain the most useful validation step.", "",
        "All class scores are uncalibrated. The case-based checkpoints retain public training intake values and labels; keep them with the local research data. "
        "Only aggregate metrics/provenance are added to documentation. Source/derived rows, model files and per-record predictions remain in ignored output directories.", "",
        "## Project changes and verification", "",
        "- `backend/ml/training/alternative_models.py`: four new learning families, training-support handling, controls and fixed fusion definitions.",
        "- `backend/ml/training/alternative_experiments.py`: fourteen-policy comparison, training-only selection, nested/hospital checks and saved models.",
        "- `backend/ml/evaluation/report_alternatives.py`: reproducible aggregate report and figure.",
        "- `backend/tests/test_alternative_models.py`: 16 checks for label exclusion, support masking, bounded splines, hierarchy probability mass, single-counted Bayes priors, train-only bins/vocabulary, deterministic retrieval and grouped selection.",
        "- `output/datasets/ktas_alternatives/`: selected research checkpoint, all eleven fitted bases, all development policy probabilities, nested predictions, selection records and aggregate results.", "",
        "Run from `backend/` using `ml/training/requirements-optimization.txt`; no CatBoost/XGBoost installation is needed for this experiment:", "",
        "```powershell",
        "python -u -B -m ml.training.alternative_experiments --jobs 3",
        "python -B -m ml.evaluation.report_alternatives --results ../output/datasets/ktas_alternatives/results.json --docs-dir ../docs",
        "python -B -m pytest -q -p no:cacheprovider tests/test_alternative_models.py",
        "```", "",
        "Use a fresh output directory for repeat runs. The selected artifact uses `ktas-alternatives-research-v1`, separate from the serving schema. "
        "The selected checkpoint reproduced all development probabilities after reload, and the runner verified both serving hashes were unchanged. "
        "No live intake field, API prediction model or workflow rule was changed. "
        "Full regression and independent artifact checks are recorded in `KTAS_ALTERNATIVE_VERIFICATION.json`.", ""]
    (docs / "KTAS_ALTERNATIVE_REPORT.md").write_text("\n".join(lines), encoding="utf-8")
    (docs / "figures").mkdir(exist_ok=True)
    rows = sorted(result["development_results"], key=lambda r: r["metrics"]["accuracy_exact"])
    fig, axes = plt.subplots(1, 2, figsize=(15, 8), gridspec_kw={"width_ratios": [1.7, 1]})
    for i, row in enumerate(rows):
        m = row["metrics"]
        axes[0].barh(i, 100*m["accuracy_exact"], color="#16836c" if row["policy"] == result["selected_policy"] else "#497fa9")
        axes[0].text(100*m["accuracy_exact"]+1, i, pct(m["accuracy_exact"]), va="center", fontsize=8)
    axes[0].set_yticks(range(len(rows)), [NAMES[r["policy"]["id"]] for r in rows], fontsize=9)
    axes[0].axvline(95, color="#ae3341", linestyle=":", label="95% target")
    axes[0].set(xlim=(0, 105), xlabel="Exact five-level accuracy (%)", title="Reused development split: 254 records")
    axes[0].legend(loc="lower right", fontsize=9)
    for row in rows:
        m = row["metrics"]
        axes[1].scatter(m["accuracy_exact"]*100, m["urgent_recall_levels_1_2"]*100, s=45,
            color="#16836c" if row["policy"] == result["selected_policy"] else "#497fa9")
    annotations = {"spline_neural_mean": ("Spline + neural", (4, 6)),
        "neural_control": ("Neural control", (3, -18)),
        "hierarchical_original": ("Hierarchy (selected)", (4, -14)),
        "hierarchical_balanced_gate": ("Balanced hierarchy", (3, 20))}
    for identifier, (label, offset) in annotations.items():
        row = next(r for r in rows if r["policy"]["id"] == identifier)
        m = row["metrics"]
        axes[1].annotate(label, (m["accuracy_exact"]*100, m["urgent_recall_levels_1_2"]*100),
                         xytext=offset, textcoords="offset points", fontsize=8)
    axes[1].set(xlim=(60, 80), ylim=(50, 87), xlabel="Accuracy (%)", ylabel="KTAS 1/2 recall (%)", title="Accuracy and urgent detection")
    axes[1].grid(alpha=.2)
    fig.suptitle("KTAS: additive, case-based, hierarchical and generative models", fontsize=15)
    fig.text(.5, .025, "Exploratory reuse of the same records. Green marks the training-CV-selected policy. Serving models unchanged.", ha="center", fontsize=10)
    fig.tight_layout(rect=(0, .06, 1, .94))
    fig.savefig(docs / "figures/ktas_alternatives.png", dpi=160)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--docs-dir", type=Path, required=True)
    args = parser.parse_args()
    render(args.results, args.docs_dir)


if __name__ == "__main__":
    main()
