"""Reads the IBM HR attrition file and returns a tidy DataFrame."""

import re
from pathlib import Path

import pandas as pd

from greenfield.utils.logger import get_logger

log = get_logger(__name__)


class BaseDatasetLoader:
    """Loads the 1,470-row IBM snapshot that the whole dataset is built from."""

    # same value on every row in the IBM file, so they carry no information
    CONSTANT_COLUMNS = ("employee_count", "over18", "standard_hours")

    # columns the later steps rely on; fail early if the file is not the expected one
    REQUIRED_COLUMNS = {
        "age", "attrition", "department", "job_role", "job_level", "monthly_income",
        "gender", "years_at_company", "total_working_years", "performance_rating",
        "job_involvement", "job_satisfaction", "environment_satisfaction",
        "percent_salary_hike", "employee_number",
    }

    def __init__(self, csv_path: Path):
        self._csv_path = Path(csv_path)

    def load(self) -> pd.DataFrame:
        if not self._csv_path.exists():
            raise FileNotFoundError(f"IBM dataset not found at {self._csv_path}")

        # the Kaggle file starts with a BOM; utf-8-sig keeps it out of the first header
        df = pd.read_csv(self._csv_path, encoding="utf-8-sig")
        df.columns = [self._to_snake_case(col) for col in df.columns]

        missing = self.REQUIRED_COLUMNS - set(df.columns)
        if missing:
            raise ValueError(f"Source file is missing columns: {sorted(missing)}")

        df = df.drop(columns=[c for c in self.CONSTANT_COLUMNS if c in df.columns])
        log.info("Loaded base dataset: %s rows, %s columns", len(df), df.shape[1])
        return df

    @staticmethod
    def _to_snake_case(name: str) -> str:
        # "YearsAtCompany" -> "years_at_company", "Over18" -> "over18"
        return re.sub(r"(?<!^)(?=[A-Z])", "_", name.strip()).lower()
