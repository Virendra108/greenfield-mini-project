"""Settings that control how big and how 'historical' the synthetic dataset is."""

from dataclasses import dataclass
from datetime import date
from pathlib import Path

# src/greenfield/synthesis/config.py -> project root is three folders up
PROJECT_ROOT = Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class SynthesisConfig:
    """All knobs for the synthesizer in one place.

    The defaults produce the dataset described in the project brief. Tests pass
    a much smaller target_rows so they run in a couple of seconds.
    """

    target_rows: int = 100_000
    seed: int = 2024

    # "today" for the generated company. Everything (hires, exits, reviews,
    # history changes) happens on or before this date.
    snapshot_date: date = date(2026, 3, 31)

    # share of employees that get extra SCD2 versions (transfer/promotion/raise)
    history_share: float = 0.20
    # how far back those changes are allowed to go
    max_history_years: int = 4

    project_count: int = 500

    # one review per employee per year, in either the mid-year or year-end cycle.
    # coverage < 1 because not everyone gets reviewed every year (new joiners,
    # people on leave, missed cycles) and it keeps the fact table a sane size.
    review_years: tuple[int, ...] = (2021, 2022, 2023, 2024, 2025)
    review_coverage: float = 0.55

    # fraction of rows made "dirty" so the SQL cleaning step has real work to do
    noise_share: float = 0.01

    raw_csv: Path = PROJECT_ROOT / "data" / "raw" / "WA_Fn-UseC_-HR-Employee-Attrition.csv"
    output_dir: Path = PROJECT_ROOT / "data" / "processed"

    def __post_init__(self):
        if self.target_rows <= 0:
            raise ValueError("target_rows must be a positive number")
        for name in ("history_share", "review_coverage", "noise_share"):
            value = getattr(self, name)
            if not 0 <= value <= 1:
                raise ValueError(f"{name} must be between 0 and 1, got {value}")
        if not self.review_years:
            raise ValueError("review_years cannot be empty")
