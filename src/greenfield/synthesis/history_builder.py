"""Creates past job versions so the warehouse has real SCD Type 2 history."""

import numpy as np
import pandas as pd

from greenfield.synthesis.config import SynthesisConfig
from greenfield.utils.logger import get_logger

log = get_logger(__name__)


class HistoryBuilder:
    """Builds one row per job "version" for every employee.

    Every employee gets a starting row from their hire date. A subset (about
    20%) also gets 1-3 earlier changes: a department transfer, a promotion or a
    salary revision. We start from the employee's current snapshot and walk
    *backwards* in time, undoing one change at a time. That way the newest
    version always matches the employees table exactly, which is what the
    SCD2 load expects.
    """

    TRACKED_COLUMNS = ("department", "job_role", "job_level", "monthly_income")
    CHANGE_TYPES = ("department_transfer", "promotion", "salary_revision")
    CHANGE_WEIGHTS = (0.25, 0.35, 0.40)
    SENIOR_ROLES = {"Manager", "Research Director", "Manufacturing Director"}

    # a change needs at least 2 years of tenure, and never in the first 6 months
    MIN_TENURE_DAYS = 730
    SETTLING_IN_DAYS = 180

    def __init__(self, employees: pd.DataFrame, base_df: pd.DataFrame, config: SynthesisConfig):
        self._emp = employees
        self._cfg = config
        self._rng = np.random.default_rng(config.seed + 1)
        self._snapshot = pd.Timestamp(config.snapshot_date)

        # which roles exist in which department, taken from the real IBM data,
        # so a transfer never produces e.g. "Sales Executive" in R&D
        self._roles_by_dept = {
            dept: sorted(roles) for dept, roles in base_df.groupby("department")["job_role"].unique().items()
        }
        self._departments = sorted(self._roles_by_dept)
        self._income_bands = base_df.groupby("job_level")["monthly_income"].agg(["min", "max"])

    def build(self) -> pd.DataFrame:
        chosen = self._pick_employees()

        unchanged = self._emp.loc[~self._emp["employee_id"].isin(chosen)]
        single_rows = unchanged[["employee_id", *self.TRACKED_COLUMNS]].copy()
        single_rows["valid_from"] = unchanged["hire_date"]
        single_rows["valid_to"] = pd.NaT
        single_rows["change_reason"] = "hire"

        changed_rows = []
        for row in self._emp.loc[self._emp["employee_id"].isin(chosen)].itertuples(index=False):
            changed_rows.extend(self._versions_for(row))

        history = pd.concat([single_rows, pd.DataFrame(changed_rows)], ignore_index=True)
        history = history.sort_values(["employee_id", "valid_from"]).reset_index(drop=True)
        history.insert(0, "history_id", np.arange(1, len(history) + 1))

        log.info(
            "Built %s history rows (%s employees with past changes)",
            f"{len(history):,}", f"{len(chosen):,}",
        )
        return history

    def _pick_employees(self) -> np.ndarray:
        last_active = self._emp["exit_date"].fillna(self._snapshot)
        tenure = (last_active - self._emp["hire_date"]).dt.days
        eligible = self._emp.loc[tenure >= self.MIN_TENURE_DAYS, "employee_id"].to_numpy()

        wanted = int(round(self._cfg.history_share * len(self._emp)))
        size = min(wanted, len(eligible))
        if size == 0:
            return np.array([], dtype=int)
        return self._rng.choice(eligible, size=size, replace=False)

    def _versions_for(self, row) -> list[dict]:
        last_active = row.exit_date if pd.notna(row.exit_date) else self._snapshot
        earliest = max(
            row.hire_date + pd.Timedelta(days=self.SETTLING_IN_DAYS),
            last_active - pd.Timedelta(days=365 * self._cfg.max_history_years),
        )

        # pick change dates newest-first, each one 5-18 months before the previous
        wanted = self._rng.choice([1, 2, 3], p=[0.50, 0.35, 0.15])
        change_dates = []
        cursor = last_active - pd.Timedelta(days=int(self._rng.integers(30, 240)))
        while len(change_dates) < wanted and cursor >= earliest:
            change_dates.append(cursor.normalize())
            cursor -= pd.Timedelta(days=int(self._rng.integers(150, 540)))

        state = {col: getattr(row, col) for col in self.TRACKED_COLUMNS}
        versions = []
        for change_date in change_dates:
            change = self._pick_change(state)
            versions.append({**state, "valid_from": change_date, "change_reason": change})
            state = self._undo(change, state)
        # whatever is left after undoing every change is what they were hired as
        versions.append({**state, "valid_from": row.hire_date, "change_reason": "hire"})
        versions.reverse()

        for i, version in enumerate(versions):
            version["employee_id"] = row.employee_id
            is_last = i == len(versions) - 1
            version["valid_to"] = pd.NaT if is_last else versions[i + 1]["valid_from"] - pd.Timedelta(days=1)
        return versions

    def _pick_change(self, state: dict) -> str:
        change = self._rng.choice(self.CHANGE_TYPES, p=self.CHANGE_WEIGHTS)
        # a level-1 employee has no lower level to have been promoted from
        if change == "promotion" and state["job_level"] <= 1:
            change = "salary_revision"
        return str(change)

    def _undo(self, change: str, state: dict) -> dict:
        """Return what the employee looked like just before `change` happened."""
        before = dict(state)

        if change == "department_transfer":
            before["department"] = self._rng.choice([d for d in self._departments if d != state["department"]])
            roles = self._roles_by_dept[before["department"]]
            if state["job_role"] == "Manager" and "Manager" in roles:
                before["job_role"] = "Manager"
            else:
                regular = [r for r in roles if r not in self.SENIOR_ROLES] or roles
                before["job_role"] = self._rng.choice(regular)
            before["monthly_income"] = self._income_for(state["job_level"], state["monthly_income"] * self._rng.uniform(0.95, 1.0))

        elif change == "promotion":
            before["job_level"] = state["job_level"] - 1
            # people usually reach a senior title through a promotion
            if state["job_role"] in self.SENIOR_ROLES and self._rng.random() < 0.5:
                regular = [r for r in self._roles_by_dept[state["department"]] if r not in self.SENIOR_ROLES]
                if regular:
                    before["job_role"] = self._rng.choice(regular)
            before["monthly_income"] = self._income_for(before["job_level"], state["monthly_income"] * self._rng.uniform(0.78, 0.90))

        else:  # salary_revision
            before["monthly_income"] = self._income_for(state["job_level"], state["monthly_income"] * self._rng.uniform(0.90, 0.97))

        before["department"] = str(before["department"])
        before["job_role"] = str(before["job_role"])
        return before

    def _income_for(self, level: int, income: float) -> int:
        low, high = self._income_bands.loc[level, ["min", "max"]]
        return int(round(min(max(income, low), high)))
