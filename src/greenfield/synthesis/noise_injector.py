"""Adds a small amount of realistic mess to the employee file."""

import numpy as np
import pandas as pd

from greenfield.utils.logger import get_logger

log = get_logger(__name__)


class NoiseInjector:
    """Makes a dirty copy of the employees table for the staging layer.

    Real HR exports are never perfectly clean. We add a few duplicates, blanks
    and badly formatted text so the staging -> OLTP SQL (CTEs + ROW_NUMBER)
    has something to clean. The clean DataFrame is left untouched.
    """

    NULLABLE_COLUMNS = ("marital_status", "education_field", "distance_from_home")

    def __init__(self, share: float, seed: int):
        self._share = share
        self._rng = np.random.default_rng(seed + 3)

    def apply(self, employees: pd.DataFrame) -> pd.DataFrame:
        df = employees.copy()
        n = len(df)

        # keep integer columns as integers even after blanks are added
        df["distance_from_home"] = df["distance_from_home"].astype("Int64")
        for col in self.NULLABLE_COLUMNS:
            df.loc[self._pick(n), col] = pd.NA

        # inconsistent spelling, the kind of thing that breaks a GROUP BY
        mask = self._pick(n)
        df.loc[mask, "department"] = df.loc[mask, "department"].str.upper() + " "
        mask = self._pick(n)
        df.loc[mask, "job_role"] = "  " + df.loc[mask, "job_role"]
        mask = self._pick(n)
        df.loc[mask, "email"] = df.loc[mask, "email"].str.upper()

        # the same employee exported twice
        duplicates = df.sample(frac=self._share, random_state=int(self._rng.integers(1_000_000)))
        df = pd.concat([df, duplicates], ignore_index=True)
        df = df.sample(frac=1, random_state=int(self._rng.integers(1_000_000))).reset_index(drop=True)

        log.info("Added noise: %s duplicate rows, ~%.0f%% dirty values per column",
                 f"{len(duplicates):,}", self._share * 100)
        return df

    def _pick(self, n: int) -> np.ndarray:
        return self._rng.random(n) < self._share
