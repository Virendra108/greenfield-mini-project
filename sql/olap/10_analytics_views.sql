-- 10_analytics_views.sql
-- Reporting views on the star schema. The Streamlit dashboard reads these
-- instead of repeating the SQL in Python.
--
--   vw_performance_yoy          ratings per year + change vs previous year (LAG)
--   vw_department_yoy           same, per department (LAG ... PARTITION BY)
--   vw_top_performers           best employees per department (DENSE_RANK)
--   vw_attrition_by_department  headcount, leavers, attrition % (RANK)
--   vw_salary_band_attrition    attrition by salary quintile (NTILE)
--   vw_attrition_risk           active employees with warning signs from
--                               their latest review (ROW_NUMBER)
--   vw_project_performance      projects ranked by review score (RANK)
--
-- "Department" in the review-based views is the department at the time of
-- the review (from the fact table), which is what SCD2 is for.

USE gf_dw;


CREATE OR REPLACE VIEW vw_performance_yoy AS
WITH yearly AS (
    SELECT dt.year_number               AS review_year,
           COUNT(*)                     AS reviews,
           AVG(f.performance_rating)    AS avg_rating,
           AVG(f.review_score)          AS avg_score
    FROM fact_performance_reviews f
    JOIN dim_date dt ON dt.date_key = f.review_date_key
    GROUP BY dt.year_number
)
SELECT review_year,
       reviews,
       ROUND(avg_rating, 2) AS avg_rating,
       ROUND(avg_score, 1)  AS avg_score,
       ROUND(avg_rating - LAG(avg_rating) OVER (ORDER BY review_year), 2) AS rating_change,
       ROUND(100 * (avg_score - LAG(avg_score) OVER (ORDER BY review_year))
                 / LAG(avg_score) OVER (ORDER BY review_year), 1)          AS score_change_pct
FROM yearly;


CREATE OR REPLACE VIEW vw_department_yoy AS
WITH yearly AS (
    SELECT dep.department_name,
           dt.year_number            AS review_year,
           COUNT(*)                  AS reviews,
           AVG(f.performance_rating) AS avg_rating
    FROM fact_performance_reviews f
    JOIN dim_date dt         ON dt.date_key = f.review_date_key
    JOIN dim_department dep  ON dep.department_key = f.department_key
    GROUP BY dep.department_name, dt.year_number
)
SELECT department_name,
       review_year,
       reviews,
       ROUND(avg_rating, 2) AS avg_rating,
       ROUND(avg_rating - LAG(avg_rating) OVER (PARTITION BY department_name
                                                ORDER BY review_year), 2) AS rating_change
FROM yearly;


CREATE OR REPLACE VIEW vw_top_performers AS
WITH employee_scores AS (
    -- only people with at least 3 reviews, so one lucky review doesn't top the list
    SELECT dep.department_name,
           e.employee_id,
           COUNT(*)                  AS reviews,
           AVG(f.performance_rating) AS avg_rating,
           AVG(f.review_score)       AS avg_score
    FROM fact_performance_reviews f
    JOIN dim_employee e     ON e.employee_key = f.employee_key
    JOIN dim_department dep ON dep.department_key = f.department_key
    GROUP BY dep.department_name, e.employee_id
    HAVING COUNT(*) >= 3
),
ranked AS (
    SELECT s.*,
           DENSE_RANK() OVER (PARTITION BY department_name ORDER BY ROUND(avg_score, 1) DESC) AS department_rank
    FROM employee_scores s
)
SELECT r.department_name,
       r.department_rank,
       r.employee_id,
       cur.full_name,
       cur.job_role         AS current_job_role,
       r.reviews,
       ROUND(r.avg_rating, 2) AS avg_rating,
       ROUND(r.avg_score, 1)  AS avg_score
FROM ranked r
JOIN dim_employee cur ON cur.employee_id = r.employee_id AND cur.is_current = 1
WHERE r.department_rank <= 10;


CREATE OR REPLACE VIEW vw_attrition_by_department AS
SELECT department_name,
       COUNT(*)                               AS employees,
       SUM(exit_date IS NOT NULL)             AS leavers,
       ROUND(100 * AVG(exit_date IS NOT NULL), 1) AS attrition_pct,
       ROUND(AVG(monthly_income))             AS avg_monthly_income,
       RANK() OVER (ORDER BY AVG(exit_date IS NOT NULL) DESC) AS attrition_rank
FROM dim_employee
WHERE is_current = 1
GROUP BY department_name;


CREATE OR REPLACE VIEW vw_salary_band_attrition AS
WITH banded AS (
    SELECT monthly_income,
           exit_date,
           NTILE(5) OVER (ORDER BY monthly_income) AS salary_band
    FROM dim_employee
    WHERE is_current = 1
)
SELECT salary_band,
       MIN(monthly_income)                   AS income_from,
       MAX(monthly_income)                   AS income_to,
       COUNT(*)                              AS employees,
       ROUND(100 * AVG(exit_date IS NOT NULL), 1) AS attrition_pct
FROM banded
GROUP BY salary_band;


CREATE OR REPLACE VIEW vw_attrition_risk AS
WITH latest_review AS (
    SELECT e.employee_id,
           f.performance_rating,
           f.job_satisfaction,
           f.environment_satisfaction,
           f.salary_hike_pct,
           dt.full_date AS review_date,
           ROW_NUMBER() OVER (PARTITION BY e.employee_id ORDER BY f.review_date_key DESC) AS recency
    FROM fact_performance_reviews f
    JOIN dim_employee e ON e.employee_key = f.employee_key
    JOIN dim_date dt    ON dt.date_key = f.review_date_key
),
scored AS (
    SELECT cur.employee_id,
           cur.full_name,
           cur.department_name,
           cur.job_role,
           cur.job_level,
           cur.monthly_income,
           lr.review_date       AS last_review_date,
           lr.performance_rating,
           lr.job_satisfaction,
           lr.environment_satisfaction,
           lr.salary_hike_pct,
           -- one point per warning sign seen in the latest review
             (lr.job_satisfaction <= 2)
           + (lr.environment_satisfaction <= 2)
           + (lr.salary_hike_pct < 13)
           + (lr.performance_rating <= 2)
           + (cur.job_level = 1)                AS risk_points
    FROM dim_employee cur
    JOIN latest_review lr ON lr.employee_id = cur.employee_id AND lr.recency = 1
    WHERE cur.is_current = 1
      AND cur.exit_date IS NULL
)
SELECT s.*,
       CASE WHEN risk_points >= 3 THEN 'High'
            WHEN risk_points = 2  THEN 'Medium'
            ELSE 'Low' END AS risk_level
FROM scored s;


CREATE OR REPLACE VIEW vw_project_performance AS
WITH per_project AS (
    SELECT p.project_id,
           p.project_name,
           p.department_name,
           p.status,
           COUNT(*)                         AS reviews,
           COUNT(DISTINCT f.employee_key)   AS people_reviewed,
           AVG(f.review_score)              AS avg_score,
           AVG(f.job_satisfaction)          AS avg_job_satisfaction
    FROM fact_performance_reviews f
    JOIN dim_project p ON p.project_key = f.project_key
    WHERE p.project_key <> 0
    GROUP BY p.project_id, p.project_name, p.department_name, p.status
)
SELECT project_id,
       project_name,
       department_name,
       status,
       reviews,
       people_reviewed,
       ROUND(avg_score, 1)            AS avg_score,
       ROUND(avg_job_satisfaction, 2) AS avg_job_satisfaction,
       -- rank 1 = weakest project, the first place to look for bottlenecks
       RANK() OVER (ORDER BY avg_score ASC) AS weakest_rank
FROM per_project;
