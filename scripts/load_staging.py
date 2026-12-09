"""Load the generated CSV files into the gf_staging schema.

Usage (from the project root, after generate_dataset.py and sql/staging/01):
    python scripts/load_staging.py
    python scripts/load_staging.py --only projects.csv employees.csv
"""

import argparse
import sys
from pathlib import Path

# scripts/ is not part of the package, so point Python at src/ to import greenfield
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from greenfield.config import DatabaseSettings  # noqa: E402
from greenfield.ingestion import StagingLoader, StagingLoadError  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Load data/processed/*.csv into gf_staging.")
    parser.add_argument("--csv-dir", type=Path, default=None,
                        help="folder with the CSV files (default data/processed)")
    parser.add_argument("--chunk-size", type=int, default=5000,
                        help="rows sent to MySQL per insert (default %(default)s)")
    parser.add_argument("--only", nargs="+", choices=list(StagingLoader.FILE_TABLE_MAP),
                        help="load just these files")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        settings = DatabaseSettings.from_env()
        loader = StagingLoader(settings, csv_dir=args.csv_dir, chunk_size=args.chunk_size)
        results = loader.load_all(only=args.only)
    except (RuntimeError, StagingLoadError) as err:
        print(f"\nStaging load failed: {err}")
        return 1

    print(f"\n{'table':<26}{'csv rows':>12}{'table rows':>12}  check")
    for r in results:
        print(f"{r.table:<26}{r.csv_rows:>12,}{r.table_rows:>12,}  {'OK' if r.ok else 'MISMATCH'}")

    return 0 if all(r.ok for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
