"""Dashboard queries that go beyond the fixed views of AnalyticsManager.

Each method answers one question on the dashboard and returns a DataFrame:
department scorecard, hiring cohorts, project health, workload, job changes
over time, salary trends and the filterable review explorer.
"""

from dataclasses import dataclass, field
from datetime import date

import pandas as pd

from greenfield.managers.base_manager import BaseManager

# project health bands, by average review score of the people on the project
HEALTHY_SCORE = 62
WATCH_SCORE = 55

# the explorer can group reviews by any of these (label -> SQL expression)
GROUP_BY_OPTIONS = {
    "Department": "dep.department_name",
    "Year": "dt.year_number",
    "Review cycle": "f.review_cycle",
    "Job role": "e.job_role",
    "Job level": "e.job_level",
    "Project": "p.project_name",
    "Rating": "f.performance_rating",
}


@dataclass
class ReviewFilter:
    """The filter row of the review explorer. Empty lists mean "no filter"."""

    departments: list[str] = field(default_factory=list)
    year_from: int | None = None
    year_to: int | None = None
    project_ids: list[int] = field(default_factory=list)
    review_cycles: list[str] = field(default_factory=list)
    job_roles: list[str] = field(default_factory=list)
    min_rating: int = 1
    max_rating: int = 5
    high_performers_only: bool = False

    def to_sql(self) -> tuple[str, dict]:
        """WHERE clause + parameters. Values are always bound, never pasted in."""
        conditions, params = ["1 = 1"], {}

        def in_list(column: str, values: list, prefix: str) -> None:
            if values:
                names = [f"{prefix}{i}" for i in range(len(values))]
                conditions.append(f"{column} IN ({', '.join(':' + n for n in names)})")
                params.update(zip(names, values))

        in_list("dep.department_name", self.departments, "dept")
        in_list("p.project_id", [int(v) for v in self.project_ids], "proj")
        in_list("f.review_cycle", self.review_cycles, "cycle")
        in_list("e.job_role", self.job_roles, "role")
        if self.year_from is not None:
            conditions.append("dt.year_number >= :year_from")
            params["year_from"] = int(self.year_from)
        if self.year_to is not None:
            conditions.append("dt.year_number <= :year_to")
            params["year_to"] = int(self.year_to)
        if (self.min_rating, self.max_rating) != (1, 5):
            conditions.append("f.performance_rating BETWEEN :min_rating AND :max_rating")
            params.update(min_rating=int(self.min_rating), max_rating=int(self.max_rating))
        if self.high_performers_only:
            conditions.append("f.performance_rating >= 4 AND f.review_score >= 75")
        return " WHERE " + " AND ".join(conditions), params


class InsightsManager(BaseManager):

    def _reviews_from(self) -> str:
        """The star join used by every review-based query."""
        return f"""
            FROM {self.dw}.fact_performance_reviews f
            JOIN {self.dw}.dim_employee e     ON e.employee_key = f.employee_key
            JOIN {self.dw}.dim_department dep ON dep.department_key = f.department_key
            JOIN {self.dw}.dim_date dt        ON dt.date_key = f.review_date_key
            JOIN {self.dw}.dim_project p      ON p.project_key = f.project_key
        """

    # -- filter choices -------------------------------------------------------

    def filter_options(self) -> dict:
        """Values for the dropdowns of the filter rows."""
        return {
            "departments": [r["department_name"] for r in self.db.fetch_all(
                f"SELECT department_name FROM {self.dw}.dim_department ORDER BY department_name")],
            "years": [int(r["year_number"]) for r in self.db.fetch_all(
                f"""SELECT DISTINCT dt.year_number FROM {self.dw}.fact_performance_reviews f
                    JOIN {self.dw}.dim_date dt ON dt.date_key = f.review_date_key ORDER BY 1""")],
            "projects": self.db.fetch_all(
                f"""SELECT project_id, project_name FROM {self.dw}.dim_project
                    WHERE project_key <> 0 ORDER BY project_name"""),
            "job_roles": [r["job_role"] for r in self.db.fetch_all(
                f"SELECT DISTINCT job_role FROM {self.dw}.dim_employee ORDER BY job_role")],
        }

    # -- department analysis ------------------------------------------------

    def department_scorecard(self, year: int) -> pd.DataFrame:
        """One row per department with its key numbers and a rank for each.

        overall_rank orders departments by the sum of their five ranks
        (rating, high performers, satisfaction: higher is better;
        attrition and high-risk share: lower is better).
        """
        return self.db.fetch_df(
            f"""
            WITH people AS (
                SELECT department_name,
                       SUM(exit_date IS NULL OR exit_date > CURDATE())        AS active_employees,
                       100 * AVG(exit_date IS NOT NULL)                       AS attrition_pct,
                       AVG(CASE WHEN exit_date IS NULL THEN monthly_income END) AS avg_monthly_income
                FROM {self.dw}.dim_employee
                WHERE is_current = 1
                GROUP BY department_name
            ),
            performance AS (
                SELECT dep.department_name,
                       COUNT(*)                                                     AS reviews,
                       AVG(f.performance_rating)                                    AS avg_rating,
                       AVG(f.review_score)                                          AS avg_score,
                       100 * AVG(f.performance_rating >= 4 AND f.review_score >= 75) AS high_performer_pct,
                       AVG(f.job_satisfaction)                                      AS avg_job_satisfaction
                FROM {self.dw}.fact_performance_reviews f
                JOIN {self.dw}.dim_department dep ON dep.department_key = f.department_key
                JOIN {self.dw}.dim_date dt        ON dt.date_key = f.review_date_key
                WHERE dt.year_number = :year
                GROUP BY dep.department_name
            ),
            risk AS (
                SELECT department_name, 100 * AVG(risk_level = 'High') AS high_risk_pct
                FROM {self.dw}.vw_attrition_risk
                GROUP BY department_name
            ),
            ranked AS (
                SELECT pe.department_name, pe.active_employees, pe.attrition_pct, pe.avg_monthly_income,
                       pf.reviews, pf.avg_rating, pf.avg_score, pf.high_performer_pct,
                       pf.avg_job_satisfaction, r.high_risk_pct,
                       RANK() OVER (ORDER BY pf.avg_rating DESC)           AS rating_rank,
                       RANK() OVER (ORDER BY pf.high_performer_pct DESC)   AS high_performer_rank,
                       RANK() OVER (ORDER BY pf.avg_job_satisfaction DESC) AS satisfaction_rank,
                       RANK() OVER (ORDER BY pe.attrition_pct ASC)         AS attrition_rank,
                       RANK() OVER (ORDER BY r.high_risk_pct ASC)          AS risk_rank
                FROM people pe
                LEFT JOIN performance pf ON pf.department_name = pe.department_name
                LEFT JOIN risk r         ON r.department_name = pe.department_name
            )
            SELECT department_name,
                   RANK() OVER (ORDER BY rating_rank + high_performer_rank + satisfaction_rank
                                         + attrition_rank + risk_rank) AS overall_rank,
                   active_employees,
                   ROUND(attrition_pct, 1)        AS attrition_pct,
                   reviews,
                   ROUND(avg_rating, 2)           AS avg_rating,
                   ROUND(avg_score, 1)            AS avg_score,
                   ROUND(high_performer_pct, 1)   AS high_performer_pct,
                   ROUND(avg_job_satisfaction, 2) AS avg_job_satisfaction,
                   ROUND(high_risk_pct, 1)        AS high_risk_pct,
                   ROUND(avg_monthly_income)      AS avg_monthly_income,
                   rating_rank, high_performer_rank, satisfaction_rank, attrition_rank, risk_rank
            FROM ranked
            ORDER BY overall_rank, department_name
            """, {"year": int(year)})

    def department_metrics_by_year(self) -> pd.DataFrame:
        """Review metrics per department and year, for the comparison lines."""
        return self.db.fetch_df(
            f"""SELECT dep.department_name, dt.year_number AS review_year,
                       COUNT(*)                                                           AS reviews,
                       ROUND(AVG(f.performance_rating), 2)                                AS avg_rating,
                       ROUND(AVG(f.review_score), 1)                                      AS avg_score,
                       ROUND(100 * AVG(f.performance_rating >= 4 AND f.review_score >= 75), 1)
                                                                                          AS high_performer_pct,
                       ROUND(AVG(f.job_satisfaction), 2)                                  AS avg_job_satisfaction,
                       ROUND(AVG(f.environment_satisfaction), 2)                          AS avg_environment_satisfaction,
                       ROUND(AVG(f.salary_hike_pct), 2)                                   AS avg_salary_hike_pct
                FROM {self.dw}.fact_performance_reviews f
                JOIN {self.dw}.dim_department dep ON dep.department_key = f.department_key
                JOIN {self.dw}.dim_date dt        ON dt.date_key = f.review_date_key
                GROUP BY dep.department_name, dt.year_number
                ORDER BY dep.department_name, review_year""")

    # -- workforce insights -------------------------------------------------

    def hiring_cohorts(self, from_year: int = 2000) -> pd.DataFrame:
        """Everyone hired in the same year forms a cohort: how many stayed,
        how many left in their first year, and how well they were rated."""
        return self.db.fetch_df(
            f"""
            WITH cohort AS (
                SELECT employee_id, hire_date, exit_date, YEAR(hire_date) AS hire_year
                FROM {self.dw}.dim_employee
                WHERE is_current = 1 AND YEAR(hire_date) >= :from_year
            ),
            ratings AS (
                SELECT e.employee_id, AVG(f.performance_rating) AS avg_rating
                FROM {self.dw}.fact_performance_reviews f
                JOIN {self.dw}.dim_employee e ON e.employee_key = f.employee_key
                GROUP BY e.employee_id
            )
            SELECT c.hire_year,
                   COUNT(*)                                                        AS hires,
                   SUM(c.exit_date IS NULL)                                        AS still_employed,
                   ROUND(100 * AVG(c.exit_date IS NULL), 1)                        AS retention_pct,
                   ROUND(100 * AVG(c.exit_date IS NOT NULL
                                   AND DATEDIFF(c.exit_date, c.hire_date) < 365), 1) AS left_first_year_pct,
                   ROUND(AVG(DATEDIFF(COALESCE(c.exit_date, CURDATE()), c.hire_date)) / 365.25, 1)
                                                                                   AS avg_tenure_years,
                   ROUND(AVG(r.avg_rating), 2)                                     AS avg_rating
            FROM cohort c
            LEFT JOIN ratings r ON r.employee_id = c.employee_id
            GROUP BY c.hire_year
            ORDER BY c.hire_year""", {"from_year": int(from_year)})

    # -- projects & workload ------------------------------------------------

    def project_portfolio(self) -> pd.DataFrame:
        """Every project with its current team, review results and a health band."""
        return self.db.fetch_df(
            f"""
            WITH team AS (
                SELECT project_id,
                       COUNT(DISTINCT employee_id)  AS team_size,
                       SUM(allocation_pct) / 100    AS team_fte
                FROM {self.oltp}.project_assignments
                WHERE start_date <= CURDATE() AND (end_date IS NULL OR end_date >= CURDATE())
                GROUP BY project_id
            ),
            reviews AS (
                SELECT p.project_id,
                       COUNT(*)                AS reviews,
                       AVG(f.review_score)     AS avg_score,
                       AVG(f.job_satisfaction) AS avg_job_satisfaction,
                       MAX(dt.full_date)       AS last_review_date
                FROM {self.dw}.fact_performance_reviews f
                JOIN {self.dw}.dim_project p ON p.project_key = f.project_key
                JOIN {self.dw}.dim_date dt   ON dt.date_key = f.review_date_key
                WHERE p.project_key <> 0
                GROUP BY p.project_id
            )
            SELECT p.project_id, p.project_name, p.department_name, p.status, p.start_date, p.end_date,
                   COALESCE(t.team_size, 0)            AS team_size,
                   ROUND(COALESCE(t.team_fte, 0), 1)   AS team_fte,
                   COALESCE(r.reviews, 0)              AS reviews,
                   ROUND(r.avg_score, 1)               AS avg_score,
                   ROUND(r.avg_job_satisfaction, 2)    AS avg_job_satisfaction,
                   r.last_review_date,
                   CASE WHEN r.reviews IS NULL          THEN 'No reviews yet'
                        WHEN r.avg_score >= :healthy    THEN 'Healthy'
                        WHEN r.avg_score >= :watch      THEN 'Watch'
                        ELSE 'At risk' END             AS health
            FROM {self.dw}.dim_project p
            LEFT JOIN team t    ON t.project_id = p.project_id
            LEFT JOIN reviews r ON r.project_id = p.project_id
            WHERE p.project_key <> 0
            ORDER BY p.project_name""", {"healthy": HEALTHY_SCORE, "watch": WATCH_SCORE})

    def workload(self, as_of: date | None = None) -> pd.DataFrame:
        """Active employees by how much of their time is booked on projects."""
        return self.db.fetch_df(
            f"""
            WITH booked AS (
                SELECT e.employee_id, d.department_name,
                       COALESCE(SUM(a.allocation_pct), 0) AS allocation_pct
                FROM {self.oltp}.employees e
                JOIN {self.oltp}.job_roles r   ON r.job_role_id = e.job_role_id
                JOIN {self.oltp}.departments d ON d.department_id = r.department_id
                LEFT JOIN {self.oltp}.project_assignments a
                       ON a.employee_id = e.employee_id
                      AND a.start_date <= :as_of
                      AND (a.end_date IS NULL OR a.end_date >= :as_of)
                WHERE e.exit_date IS NULL OR e.exit_date > :as_of
                GROUP BY e.employee_id, d.department_name
            )
            SELECT department_name,
                   CASE WHEN allocation_pct = 0   THEN '0% (bench)'
                        WHEN allocation_pct <= 50 THEN '1-50%'
                        WHEN allocation_pct < 100 THEN '51-99%'
                        ELSE '100%' END AS allocation_band,
                   COUNT(*) AS employees
            FROM booked
            GROUP BY department_name, allocation_band
            ORDER BY department_name, MIN(allocation_pct)""",
            {"as_of": as_of or date.today()})

    # -- history across departments, roles and salary -------------------------

    def _version_changes(self) -> str:
        """CTE comparing each dim_employee version with the one before it (LAG)."""
        return f"""
            WITH versions AS (
                SELECT employee_id, start_date, department_name, job_role, job_level, monthly_income,
                       LAG(department_name) OVER w AS prev_department,
                       LAG(job_role)        OVER w AS prev_role,
                       LAG(job_level)       OVER w AS prev_level,
                       LAG(monthly_income)  OVER w AS prev_income
                FROM {self.dw}.dim_employee
                WINDOW w AS (PARTITION BY employee_id ORDER BY start_date)
            )
        """

    def job_changes_by_year(self) -> pd.DataFrame:
        """Transfers, promotions and pay rises per year, from the SCD2 versions."""
        return self.db.fetch_df(
            self._version_changes() + """
            SELECT YEAR(start_date)                                              AS change_year,
                   SUM(department_name <> prev_department)                       AS transfers,
                   SUM(department_name = prev_department AND job_level > prev_level) AS promotions,
                   SUM(department_name = prev_department AND job_level = prev_level
                       AND job_role = prev_role)                                 AS pay_rises,
                   ROUND(AVG(100 * (monthly_income - prev_income) / prev_income), 1)
                                                                                 AS avg_income_change_pct
            FROM versions
            WHERE prev_department IS NOT NULL
            GROUP BY YEAR(start_date)
            ORDER BY change_year""")

    def transfer_flows(self, year_from: int | None = None, year_to: int | None = None) -> pd.DataFrame:
        """How many people moved from one department to another."""
        sql = self._version_changes() + """
            SELECT prev_department AS from_department, department_name AS to_department,
                   COUNT(*) AS transfers
            FROM versions
            WHERE prev_department IS NOT NULL AND department_name <> prev_department"""
        params = {}
        if year_from is not None:
            sql += " AND YEAR(start_date) >= :year_from"
            params["year_from"] = int(year_from)
        if year_to is not None:
            sql += " AND YEAR(start_date) <= :year_to"
            params["year_to"] = int(year_to)
        return self.db.fetch_df(sql + " GROUP BY prev_department, department_name ORDER BY transfers DESC",
                                params)

    def salary_trend(self, by: str = "department") -> pd.DataFrame:
        """Average monthly income at review time per year, per department or job role.

        Uses monthly_income_at_review from the fact table, so each year shows
        what people earned then, not what they earn today.
        """
        group = {"department": "dep.department_name", "job_role": "e.job_role"}[by]
        return self.db.fetch_df(
            f"""SELECT {group} AS group_name, dt.year_number AS review_year,
                       COUNT(*)                                AS reviews,
                       ROUND(AVG(f.monthly_income_at_review))  AS avg_monthly_income
                FROM {self.dw}.fact_performance_reviews f
                JOIN {self.dw}.dim_employee e     ON e.employee_key = f.employee_key
                JOIN {self.dw}.dim_department dep ON dep.department_key = f.department_key
                JOIN {self.dw}.dim_date dt        ON dt.date_key = f.review_date_key
                GROUP BY {group}, dt.year_number
                ORDER BY group_name, review_year""")

    # -- review explorer ----------------------------------------------------------

    def explore_reviews(self, filters: ReviewFilter, group_by: str = "Department") -> pd.DataFrame:
        """Review metrics for the filtered slice, grouped by one dimension."""
        if group_by not in GROUP_BY_OPTIONS:
            raise ValueError(f"group_by must be one of {', '.join(GROUP_BY_OPTIONS)}")
        expression = GROUP_BY_OPTIONS[group_by]
        where, params = filters.to_sql()
        return self.db.fetch_df(
            f"""SELECT {expression} AS group_value,
                       COUNT(*)                                                         AS reviews,
                       COUNT(DISTINCT e.employee_id)                                    AS employees,
                       ROUND(AVG(f.performance_rating), 2)                              AS avg_rating,
                       ROUND(AVG(f.review_score), 1)                                    AS avg_score,
                       ROUND(100 * AVG(f.performance_rating >= 4 AND f.review_score >= 75), 1)
                                                                                        AS high_performer_pct,
                       ROUND(AVG(f.job_satisfaction), 2)                                AS avg_job_satisfaction,
                       ROUND(AVG(f.salary_hike_pct), 2)                                 AS avg_salary_hike_pct
                {self._reviews_from()} {where}
                GROUP BY {expression}
                ORDER BY {expression}""", params)

    def review_rows(self, filters: ReviewFilter, limit: int = 500) -> pd.DataFrame:
        """The individual reviews behind the explorer, newest first."""
        where, params = filters.to_sql()
        params["limit"] = int(limit)
        return self.db.fetch_df(
            f"""SELECT f.review_id, dt.full_date AS review_date, f.review_cycle, e.employee_id,
                       e.full_name, dep.department_name, e.job_role, e.job_level,
                       NULLIF(p.project_name, 'No Project') AS project_name,
                       f.performance_rating, f.review_score, f.job_satisfaction,
                       f.environment_satisfaction, f.salary_hike_pct
                {self._reviews_from()} {where}
                ORDER BY f.review_date_key DESC, f.review_id DESC
                LIMIT :limit""", params)
