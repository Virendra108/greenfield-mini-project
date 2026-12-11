"""Read-only queries on the warehouse (gf_dw) for the dashboard, plus refresh.

Most methods read the views from sql/olap/10_analytics_views.sql and return
pandas DataFrames, ready for st.dataframe() or a Plotly chart.
"""

import pandas as pd

from greenfield.managers.base_manager import BaseManager


class AnalyticsManager(BaseManager):

    # -- headline numbers ---------------------------------------------------

    def kpis(self) -> dict:
        """Numbers for the KPI tiles at the top of the dashboard."""
        people = self.db.fetch_one(
            f"""SELECT COUNT(*)                                        AS employees,
                       SUM(exit_date IS NULL OR exit_date > CURDATE()) AS active_employees,
                       ROUND(100 * AVG(exit_date IS NOT NULL), 1)     AS attrition_pct,
                       ROUND(AVG(monthly_income))                      AS avg_monthly_income
                FROM {self.dw}.dim_employee WHERE is_current = 1""")
        reviews = self.db.fetch_one(
            f"""WITH latest AS (SELECT MAX(d.year_number) AS yr
                                FROM {self.dw}.fact_performance_reviews f
                                JOIN {self.dw}.dim_date d ON d.date_key = f.review_date_key)
                SELECT COUNT(*)                                     AS reviews,
                       MAX(l.yr)                                    AS latest_year,
                       ROUND(AVG(CASE WHEN d.year_number = l.yr THEN f.performance_rating END), 2)
                                                                    AS avg_rating_latest_year,
                       ROUND(100 * AVG(f.performance_rating >= 4 AND f.review_score >= 75), 1)
                                                                    AS high_performer_pct
                FROM {self.dw}.fact_performance_reviews f
                JOIN {self.dw}.dim_date d ON d.date_key = f.review_date_key
                CROSS JOIN latest l""")
        return {key: self._plain(value) for key, value in {**people, **reviews}.items()}

    # -- views ----------------------------------------------------------------

    def performance_yoy(self) -> pd.DataFrame:
        return self.db.fetch_df(f"SELECT * FROM {self.dw}.vw_performance_yoy ORDER BY review_year")

    def department_yoy(self, department: str | None = None) -> pd.DataFrame:
        sql = f"SELECT * FROM {self.dw}.vw_department_yoy"
        if department:
            return self.db.fetch_df(sql + " WHERE department_name = :dept ORDER BY review_year",
                                    {"dept": department})
        return self.db.fetch_df(sql + " ORDER BY department_name, review_year")

    def top_performers(self, department: str | None = None, top_n: int = 10) -> pd.DataFrame:
        sql = f"SELECT * FROM {self.dw}.vw_top_performers WHERE department_rank <= :n"
        params = {"n": int(top_n)}
        if department:
            sql += " AND department_name = :dept"
            params["dept"] = department
        return self.db.fetch_df(sql + " ORDER BY department_name, department_rank, avg_rating DESC", params)

    def attrition_by_department(self) -> pd.DataFrame:
        return self.db.fetch_df(f"SELECT * FROM {self.dw}.vw_attrition_by_department ORDER BY attrition_rank")

    def salary_band_attrition(self) -> pd.DataFrame:
        return self.db.fetch_df(f"SELECT * FROM {self.dw}.vw_salary_band_attrition ORDER BY salary_band")

    def attrition_risk(self, risk_level: str | None = None, department: str | None = None,
                       limit: int = 200) -> pd.DataFrame:
        conditions, params = ["1 = 1"], {"limit": int(limit)}
        if risk_level:
            conditions.append("risk_level = :level")
            params["level"] = risk_level
        if department:
            conditions.append("department_name = :dept")
            params["dept"] = department
        return self.db.fetch_df(
            f"SELECT * FROM {self.dw}.vw_attrition_risk WHERE {' AND '.join(conditions)} "
            "ORDER BY risk_points DESC, last_review_date DESC LIMIT :limit", params)

    def risk_summary(self) -> pd.DataFrame:
        return self.db.fetch_df(
            f"""SELECT department_name, risk_level, COUNT(*) AS employees
                FROM {self.dw}.vw_attrition_risk
                GROUP BY department_name, risk_level ORDER BY department_name, risk_level""")

    def project_performance(self, weakest_first: bool = True, limit: int = 20) -> pd.DataFrame:
        order = "weakest_rank ASC" if weakest_first else "weakest_rank DESC"
        return self.db.fetch_df(
            f"SELECT * FROM {self.dw}.vw_project_performance ORDER BY {order} LIMIT :limit",
            {"limit": int(limit)})

    def employee_timeline(self, employee_id: int) -> pd.DataFrame:
        """Every review of one person with the department/role they had at the time."""
        return self.db.fetch_df(
            f"""SELECT d.full_date AS review_date, f.review_cycle, e.employee_key,
                       e.department_name, e.job_role, e.job_level,
                       f.performance_rating, f.review_score, f.monthly_income_at_review
                FROM {self.dw}.fact_performance_reviews f
                JOIN {self.dw}.dim_employee e ON e.employee_key = f.employee_key
                JOIN {self.dw}.dim_date d     ON d.date_key = f.review_date_key
                WHERE e.employee_id = :id ORDER BY d.full_date""",
            {"id": employee_id})

    # -- refresh & checks ------------------------------------------------------

    def refresh_warehouse(self) -> pd.DataFrame:
        """Incremental refresh of all dimensions and facts from OLTP.
        Returns the row-count summary printed by the procedure."""
        tables = self.db.call_procedure(f"{self.dw}.sp_run_warehouse_etl")
        return tables[-1] if tables else pd.DataFrame()

    def validate(self) -> pd.DataFrame:
        tables = self.db.call_procedure(f"{self.dw}.sp_validate_warehouse")
        return tables[-1] if tables else pd.DataFrame(columns=["check_name", "problems"])

    def is_healthy(self) -> bool:
        return int(self.validate()["problems"].sum()) == 0

    @staticmethod
    def _plain(value):
        # MySQL returns Decimal for AVG/SUM; plain numbers are easier to format
        if value is None:
            return None
        try:
            number = float(value)
        except (TypeError, ValueError):
            return value
        return int(number) if number.is_integer() else number
