"""Generates projects, project assignments and performance reviews."""

from datetime import date

import numpy as np
import pandas as pd

from greenfield.synthesis.config import SynthesisConfig
from greenfield.utils.logger import get_logger

log = get_logger(__name__)


class ActivityBuilder:
    """Everything an employee *does*: projects they work on and reviews they get.

    The IBM file has none of this, so it is generated around the employee
    population built by VolumeScaler. Dates always respect the employee's hire
    and exit dates.
    """

    CODENAMES = (
        "Aurora", "Beacon", "Cedar", "Comet", "Delta", "Ember", "Falcon", "Granite",
        "Harbor", "Horizon", "Indigo", "Juniper", "Kestrel", "Lumen", "Meridian",
        "Nimbus", "Orchid", "Pinnacle", "Quartz", "Redwood", "Sapphire", "Summit",
        "Tundra", "Vertex", "Willow", "Zephyr", "Atlas", "Banyan", "Cobalt", "Onyx",
    )
    THEMES = (
        "CRM Rollout", "Data Lake", "Payroll Revamp", "Clinical Trial Portal",
        "Lab Automation", "Sales Analytics", "Cloud Migration", "Vendor Onboarding",
        "Compliance Audit", "Mobile App", "Supply Chain Tracker", "HR Self-Service",
        "Quality Dashboard", "Customer Portal", "Billing Upgrade", "Research Archive",
        "Forecasting Engine", "Security Hardening", "Training Platform", "Field Sales Kit",
    )
    PROJECT_ROLES = ("Developer", "Analyst", "Tester", "Team Lead", "Consultant", "Coordinator")
    PROJECT_ROLE_WEIGHTS = (0.35, 0.25, 0.15, 0.08, 0.10, 0.07)

    # people on two projects split their time; every pair adds up to <= 100%
    SPLIT_ALLOCATIONS = ((50, 50), (60, 40), (70, 30), (50, 25), (40, 40))

    PROJECTS_START_FROM = date(2019, 1, 1)

    def __init__(self, employees: pd.DataFrame, config: SynthesisConfig):
        self._emp = employees
        self._cfg = config
        self._rng = np.random.default_rng(config.seed + 2)
        self._snapshot = pd.Timestamp(config.snapshot_date)
        self._last_active = employees["exit_date"].fillna(self._snapshot)

    def build_projects(self) -> pd.DataFrame:
        names = [f"{code} {theme}" for code in self.CODENAMES for theme in self.THEMES]
        if self._cfg.project_count > len(names):
            raise ValueError(f"Only {len(names)} unique project names available")
        self._rng.shuffle(names)
        n = self._cfg.project_count

        # bigger departments run more projects
        dept_share = self._emp["department"].value_counts(normalize=True)
        departments = self._rng.choice(dept_share.index.to_numpy(), n, p=dept_share.to_numpy())

        first_day = pd.Timestamp(self.PROJECTS_START_FROM)
        span_days = (self._snapshot - pd.Timedelta(days=90) - first_day).days
        start = first_day + pd.to_timedelta(self._rng.integers(0, span_days, n), unit="D")
        planned_end = start + pd.to_timedelta(self._rng.integers(120, 901, n), unit="D")

        finished = planned_end < self._snapshot
        open_status = self._rng.choice(["Active", "On Hold"], n, p=[0.85, 0.15])
        projects = pd.DataFrame({
            "project_id": np.arange(1, n + 1),
            "project_name": names[:n],
            "department": departments,
            "status": np.where(finished, "Completed", open_status),
            "start_date": start,
            # open projects have no end date yet
            "end_date": pd.Series(planned_end).where(finished),
        })
        log.info("Built %s projects", f"{len(projects):,}")
        return projects

    def build_assignments(self, projects: pd.DataFrame) -> pd.DataFrame:
        proj_ids = projects["project_id"].to_numpy()
        proj_start = projects["start_date"].to_numpy()
        proj_end = projects["end_date"].fillna(self._snapshot).to_numpy()
        proj_open = projects["end_date"].isna().to_numpy()
        all_projects = np.arange(len(projects))
        by_dept = {dept: np.flatnonzero(projects["department"].to_numpy() == dept)
                   for dept in projects["department"].unique()}

        emp_ids = self._emp["employee_id"].to_numpy()
        emp_dept = self._emp["department"].to_numpy()
        hired = self._emp["hire_date"].to_numpy()
        last_day = self._last_active.to_numpy()
        still_here = self._emp["exit_date"].isna().to_numpy()

        n = len(self._emp)
        on_a_project = self._rng.random(n) < 0.75
        on_two = on_a_project & (self._rng.random(n) < 0.20)

        rows = []
        for i in np.flatnonzero(on_a_project):
            # mostly staffed from their own department, sometimes cross-team
            pool = by_dept.get(emp_dept[i], all_projects) if self._rng.random() < 0.8 else all_projects
            candidates = pool[(proj_start[pool] <= last_day[i]) & (proj_end[pool] >= hired[i])]
            if len(candidates) == 0:
                candidates = all_projects[(proj_start <= last_day[i]) & (proj_end >= hired[i])]
            if len(candidates) == 0:
                continue  # joined after every project ended

            count = 2 if on_two[i] and len(candidates) > 1 else 1
            picks = self._rng.choice(candidates, size=count, replace=False)
            if count == 1:
                allocations = (int(self._rng.choice([50, 75, 100], p=[0.30, 0.35, 0.35])),)
            else:
                allocations = self.SPLIT_ALLOCATIONS[self._rng.integers(len(self.SPLIT_ALLOCATIONS))]

            for p, allocation in zip(picks, allocations):
                window_start = max(proj_start[p], hired[i])
                window_end = min(proj_end[p], last_day[i])
                start = min(window_start + np.timedelta64(int(self._rng.integers(0, 45)), "D"), window_end)
                ongoing = proj_open[p] and still_here[i]
                rows.append({
                    "employee_id": emp_ids[i],
                    "project_id": proj_ids[p],
                    "project_role": self._rng.choice(self.PROJECT_ROLES, p=self.PROJECT_ROLE_WEIGHTS),
                    "allocation_pct": allocation,
                    "start_date": start,
                    "end_date": pd.NaT if ongoing else window_end,
                })

        assignments = pd.DataFrame(rows)
        assignments.insert(0, "assignment_id", np.arange(1, len(assignments) + 1))
        log.info("Built %s project assignments", f"{len(assignments):,}")
        return assignments

    def build_reviews(self, assignments: pd.DataFrame) -> pd.DataFrame:
        years = np.array(self._cfg.review_years)
        n_emp, n_years = len(self._emp), len(years)

        # one candidate review per employee per year, vectorised (no python loop)
        emp_idx = np.repeat(np.arange(n_emp), n_years)
        year_idx = np.tile(np.arange(n_years), n_emp)
        size = len(emp_idx)

        # mid-year reviews land late June / early July, year-end ones in December
        mid_year = np.array([np.datetime64(f"{y}-06-15") for y in years])
        year_end = np.array([np.datetime64(f"{y}-12-01") for y in years])
        is_mid_year = self._rng.random(size) < 0.5
        cycle_start = np.where(is_mid_year, mid_year[year_idx], year_end[year_idx])
        review_date = (cycle_start + self._rng.integers(0, 25, size).astype("timedelta64[D]")).astype("datetime64[ns]")

        hired = self._emp["hire_date"].to_numpy()[emp_idx]
        last_day = self._last_active.to_numpy()[emp_idx]
        # new joiners get their first review only after ~3 months
        keep = (
            (review_date >= hired + np.timedelta64(90, "D"))
            & (review_date <= last_day)
            & (self._rng.random(size) < self._cfg.review_coverage)
        )
        emp_idx, year_idx, review_date, is_mid_year = emp_idx[keep], year_idx[keep], review_date[keep], is_mid_year[keep]

        emp = self._emp.iloc[emp_idx].reset_index(drop=True)
        reviews = pd.DataFrame({
            "employee_id": emp["employee_id"],
            "review_date": review_date,
            "review_cycle": np.where(is_mid_year, "Mid-Year", "Year-End"),
        })
        reviews = pd.concat([reviews, self._score(emp, years[year_idx])], axis=1)

        reviews = reviews.sort_values(["review_date", "employee_id"]).reset_index(drop=True)
        reviews.insert(0, "review_id", np.arange(1, len(reviews) + 1))
        reviews = self._link_projects(reviews, assignments)

        log.info("Built %s performance reviews", f"{len(reviews):,}")
        return reviews

    def _score(self, emp: pd.DataFrame, review_year: np.ndarray) -> pd.DataFrame:
        n = len(emp)
        # IBM rating is only ever 3 or 4. Spread it out using involvement, a small
        # upward trend over the years, a dip for people who later left, and noise.
        raw = (
            emp["performance_rating"].to_numpy()
            + (review_year - 2023) * 0.08
            + (emp["job_involvement"].to_numpy() - 2.5) * 0.25
            - (emp["attrition"].to_numpy() == "Yes") * 0.25
            + self._rng.normal(-0.15, 0.6, n)
        )
        rating = np.clip(np.round(raw), 1, 5).astype(int)
        score = np.clip(rating * 17 + self._rng.normal(8, 6, n), 0, 100).round(1)

        def wobble(values):
            # yearly survey answers move a little around the employee's usual score
            return np.clip(values + self._rng.choice([-1, 0, 0, 0, 1], n), 1, 4)

        hike = emp["percent_salary_hike"].to_numpy() + (rating - 3) * 1.5 + self._rng.normal(0, 1.2, n)
        return pd.DataFrame({
            "performance_rating": rating,
            "review_score": score,
            "job_satisfaction": wobble(emp["job_satisfaction"].to_numpy()),
            "environment_satisfaction": wobble(emp["environment_satisfaction"].to_numpy()),
            "salary_hike_pct": np.clip(hike, 0, 25).round(2),
        })

    def _link_projects(self, reviews: pd.DataFrame, assignments: pd.DataFrame) -> pd.DataFrame:
        """Tag each review with the project the employee was on at that time."""
        pairs = reviews[["review_id", "employee_id", "review_date"]].merge(
            assignments[["employee_id", "project_id", "start_date", "end_date"]], on="employee_id"
        )
        active = (pairs["start_date"] <= pairs["review_date"]) & (
            pairs["end_date"].isna() | (pairs["end_date"] >= pairs["review_date"])
        )
        # if two projects overlap, take the one with the lower id (stable choice)
        on_project = (
            pairs.loc[active].sort_values(["review_id", "project_id"])
            .drop_duplicates("review_id").set_index("review_id")["project_id"]
        )
        reviews.insert(2, "project_id", reviews["review_id"].map(on_project).astype("Int64"))
        return reviews
