"""Grows the 1,470 IBM rows into a 100k+ employee population."""

import numpy as np
import pandas as pd
from faker import Faker

from greenfield.synthesis.config import SynthesisConfig
from greenfield.utils.logger import get_logger

log = get_logger(__name__)


class VolumeScaler:
    """Resamples real IBM profiles, then varies them so no two rows look cloned.

    Plain resampling would give every profile ~68 identical copies. To avoid
    that we nudge the numeric columns, occasionally re-draw categories and
    attach a brand-new identity (name, email, city, hire date) to every row.
    """

    FIRST_EMPLOYEE_ID = 100001
    # .example is a reserved TLD, so these addresses can never reach a real inbox
    EMAIL_DOMAIN = "greenfieldcorp.example"

    # column -> how much it can move (integer +/- step, or a % for money columns)
    INT_SHIFTS = {
        "age": 3,
        "distance_from_home": 3,
        "total_working_years": 1,
        "years_at_company": 1,
        "num_companies_worked": 1,
        "percent_salary_hike": 1,
    }
    PCT_SHIFTS = {
        "monthly_income": 0.07,
        "daily_rate": 0.05,
        "hourly_rate": 0.05,
        "monthly_rate": 0.05,
    }
    REDRAW_COLUMNS = ("business_travel", "marital_status", "over_time", "education_field")
    SCORE_COLUMNS = (
        "environment_satisfaction", "job_satisfaction", "relationship_satisfaction",
        "work_life_balance", "job_involvement",
    )
    TENURE_COLUMNS = ("years_in_current_role", "years_since_last_promotion", "years_with_curr_manager")

    def __init__(self, base_df: pd.DataFrame, config: SynthesisConfig):
        self._base = base_df
        self._cfg = config
        self._rng = np.random.default_rng(config.seed)
        self._faker = Faker(["en_IN", "en_US", "en_GB"])
        self._faker.seed_instance(config.seed)

    def scale(self) -> pd.DataFrame:
        n = self._cfg.target_rows
        picks = self._rng.integers(0, len(self._base), size=n)
        df = self._base.iloc[picks].reset_index(drop=True)
        # keep the IBM id for lineage, our own id becomes the business key
        df = df.rename(columns={"employee_number": "source_employee_number"})

        df = self._jitter_numbers(df)
        df = self._redraw_some_categories(df)
        df = self._fix_consistency(df)
        df.insert(0, "employee_id", np.arange(self.FIRST_EMPLOYEE_ID, self.FIRST_EMPLOYEE_ID + n))
        df = self._attach_identity(df)
        df = self._attach_dates(df)

        log.info("Scaled base data to %s employees", f"{len(df):,}")
        return df

    def _jitter_numbers(self, df: pd.DataFrame) -> pd.DataFrame:
        n = len(df)
        for col, step in self.INT_SHIFTS.items():
            df[col] = df[col] + self._rng.integers(-step, step + 1, n)
        for col, pct in self.PCT_SHIFTS.items():
            df[col] = (df[col] * self._rng.normal(1.0, pct, n)).round()

        # never let a value leave the range seen in the real data
        for col in list(self.INT_SHIFTS) + list(self.PCT_SHIFTS):
            df[col] = df[col].clip(self._base[col].min(), self._base[col].max()).astype(int)
        return df

    def _redraw_some_categories(self, df: pd.DataFrame) -> pd.DataFrame:
        n = len(df)
        # ~10% of rows get a fresh value, sampled from the real column so the
        # overall distribution stays the same
        for col in self.REDRAW_COLUMNS:
            mask = self._rng.random(n) < 0.10
            df.loc[mask, col] = self._rng.choice(self._base[col].to_numpy(), mask.sum())

        # 1-4 survey scores: most stay put, a few move by one point
        for col in self.SCORE_COLUMNS:
            shift = self._rng.choice([-1, 0, 0, 0, 0, 0, 1], n)
            df[col] = (df[col] + shift).clip(1, 4)
        return df

    def _fix_consistency(self, df: pd.DataFrame) -> pd.DataFrame:
        # income has to stay inside the band of the employee's job level
        bands = self._base.groupby("job_level")["monthly_income"].agg(["min", "max"])
        low = df["job_level"].map(bands["min"])
        high = df["job_level"].map(bands["max"])
        df["monthly_income"] = df["monthly_income"].clip(low, high).astype(int)

        # nobody starts working before 18, and company tenure can't beat career length
        df["total_working_years"] = np.minimum(df["total_working_years"], df["age"] - 18).clip(lower=0)
        df["years_at_company"] = np.minimum(df["years_at_company"], df["total_working_years"])
        for col in self.TENURE_COLUMNS:
            df[col] = np.minimum(df[col], df["years_at_company"])
        return df

    def _attach_identity(self, df: pd.DataFrame) -> pd.DataFrame:
        n = len(df)
        # calling Faker 100k times is slow, so build name pools once and sample from them
        male_names = np.array([self._faker.first_name_male() for _ in range(1500)])
        female_names = np.array([self._faker.first_name_female() for _ in range(1500)])
        surnames = np.array([self._faker.last_name() for _ in range(2500)])
        cities = np.array(sorted({self._faker.city() for _ in range(400)}))

        is_male = (df["gender"] == "Male").to_numpy()
        first = np.where(is_male, self._rng.choice(male_names, n), self._rng.choice(female_names, n))
        last = self._rng.choice(surnames, n)

        first_s = pd.Series(first)
        last_s = pd.Series(last)
        # employee_id in the address keeps every email unique even for repeated names
        email = (
            first_s.str.lower().str.replace(r"[^a-z]", "", regex=True) + "."
            + last_s.str.lower().str.replace(r"[^a-z]", "", regex=True) + "."
            + df["employee_id"].astype(str) + "@" + self.EMAIL_DOMAIN
        )

        df.insert(1, "first_name", first)
        df.insert(2, "last_name", last)
        df.insert(3, "email", email)
        df.insert(4, "city", self._rng.choice(cities, n))
        return df

    def _attach_dates(self, df: pd.DataFrame) -> pd.DataFrame:
        n = len(df)
        snapshot = pd.Timestamp(self._cfg.snapshot_date)

        # leavers walked out some time in the 18 months before the snapshot
        is_leaver = (df["attrition"] == "Yes").to_numpy()
        exit_gap = pd.to_timedelta(self._rng.integers(15, 548, n), unit="D")
        exit_date = pd.Series(snapshot - exit_gap).where(is_leaver)

        # IBM only gives YearsAtCompany, so back-calculate the hire date from the
        # last day the person was with us (exit date, or the snapshot if still here)
        last_active = exit_date.fillna(snapshot)
        tenure_days = df["years_at_company"].to_numpy() * 365 + self._rng.integers(0, 365, n)
        tenure_days = np.maximum(tenure_days, 45)
        df["hire_date"] = last_active - pd.to_timedelta(tenure_days, unit="D")
        df["exit_date"] = exit_date
        return df
