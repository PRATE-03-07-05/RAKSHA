"""Exploratory larger weighted networks on the separate native NHAMCS task."""
import argparse
from pathlib import Path

from .nhamcs_benchmark import run

SPECS = [
    {"id": "small_relu_reference", "layers": [32, 16], "activation": "relu", "balance": .5},
    {"id": "large_he_sqrt_weights", "layers": [128, 64], "activation": "relu", "balance": 0.,
     "initialization": "he_normal", "weight_power": .5},
    {"id": "deep_he_urgent_weights", "layers": [256, 128, 64], "activation": "relu", "balance": 0.,
     "initialization": "he_normal", "weight_power": .5, "urgent_weight": 1.5, "alpha": .3, "lr": .0005},
    {"id": "large_tanh_clinical_weights", "layers": [128, 64], "activation": "tanh", "balance": 0.,
     "weight_power": .5, "clinical_signals": True, "lr": .0005},
]
for spec in SPECS:
    spec.update({"family": "neural_network", "solver": "adam", "weight_cap": 4., "max_epochs": 150, "patience": 15})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("../output/datasets/nhamcs_2019_2022/native_intake.csv"))
    parser.add_argument("--output-dir", type=Path, default=Path("../output/datasets/nhamcs_larger_networks/research_models"))
    parser.add_argument("--report", type=Path, default=Path("../docs/NHAMCS_LARGER_NETWORK_RESULTS.json"))
    parser.add_argument("--seed", type=int, default=42)
    run(parser.parse_args(), specs=SPECS, exploratory_repeat=True)


if __name__ == "__main__":
    main()
