"""Build the synthetic Greenfield dataset from the IBM HR file.

Usage (from the project root):
    python scripts/generate_dataset.py
    python scripts/generate_dataset.py --rows 20000 --seed 7
"""

import argparse
import sys
import warnings
from dataclasses import replace
from pathlib import Path

# scripts/ is not part of the package, so point Python at src/ to import greenfield
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from greenfield.synthesis import DataSynthesizer, SynthesisConfig  # noqa: E402

# pandas 2.x triggers this inside its own date maths on numpy 2.5; harmless
warnings.filterwarnings("ignore", message="The 'generic' unit for NumPy timedelta", category=DeprecationWarning)


def parse_args() -> argparse.Namespace:
    defaults = SynthesisConfig()
    parser = argparse.ArgumentParser(description="Generate the synthetic employee dataset.")
    parser.add_argument("--rows", type=int, default=defaults.target_rows,
                        help=f"number of employees to generate (default {defaults.target_rows:,})")
    parser.add_argument("--seed", type=int, default=defaults.seed,
                        help="random seed, same seed = same data (default %(default)s)")
    parser.add_argument("--output", type=Path, default=defaults.output_dir,
                        help="folder for the CSV files (default data/processed)")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        config = replace(SynthesisConfig(), target_rows=args.rows, seed=args.seed, output_dir=args.output)
    except ValueError as err:
        print(f"Invalid settings: {err}")
        return 1

    synthesizer = DataSynthesizer(config)
    datasets = synthesizer.run()
    synthesizer.save(datasets)
    return 0


if __name__ == "__main__":
    sys.exit(main())
