-- 04_sp_load_oltp_from_staging.sql
-- Stored procedure: gf_staging (raw) -> gf_oltp (clean, normalized).
--
-- What gets cleaned on the way:
--   * text is trimmed, emails lower-cased
--   * one spelling per department / job role: "SALES " and "Sales" are the
--     same department, the spelling seen most often wins (ROW_NUMBER)
--   * duplicate rows: the copy loaded last is kept (ROW_NUMBER over stg_row_id)
--   * rows that break a business rule or point to a missing parent are skipped
--   * job history: rows that change nothing are dropped (LAG) and every
--     valid_to is rebuilt from the next valid_from (LEAD), so versions never
--     overlap or leave gaps
--
-- This is a FULL refresh: the OLTP tables are emptied first. Use it for the
-- initial bulk load (and to rebuild a dev database), not once the app is live.
--
-- Note: the gf_ schemas use a case-insensitive collation, so comparisons like
-- d.department_name = TRIM(s.department) match 'SALES' with 'Sales'.
--
-- Run:  CALL gf_oltp.sp_load_oltp_from_staging();

USE gf_oltp;

DROP PROCEDURE IF EXISTS sp_load_oltp_from_staging;

DELIMITER $$

CREATE PROCEDURE sp_load_oltp_from_staging()
BEGIN
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        SET FOREIGN_KEY_CHECKS = 1;
        RESIGNAL;
    END;

    -- TRUNCATE is far quicker than DELETE for ~500k rows, but it commits on
    -- its own, so it runs before the transaction. Children go first.
    SET FOREIGN_KEY_CHECKS = 0;
    TRUNCATE TABLE performance_reviews;
    TRUNCATE TABLE project_assignments;
    TRUNCATE TABLE projects;
    TRUNCATE TABLE employee_role_history;
    TRUNCATE TABLE employees;
    TRUNCATE TABLE job_roles;
    TRUNCATE TABLE departments;
    SET FOREIGN_KEY_CHECKS = 1;

    START TRANSACTION;

    -- 1. departments
    INSERT INTO departments (department_name)
    WITH all_names AS (
        SELECT TRIM(department) AS raw_name FROM gf_staging.stg_employees
        UNION ALL
        SELECT TRIM(department) FROM gf_staging.stg_employee_history
        UNION ALL
        SELECT TRIM(department) FROM gf_staging.stg_projects
    ),
    spellings AS (
        -- utf8mb4_bin is case-sensitive, so 'SALES' and 'Sales' are counted apart here
        SELECT raw_name COLLATE utf8mb4_bin AS spelling, COUNT(*) AS times_seen
        FROM all_names
        WHERE raw_name <> ''
        GROUP BY raw_name COLLATE utf8mb4_bin
    ),
    ranked AS (
        SELECT spelling,
               ROW_NUMBER() OVER (PARTITION BY LOWER(spelling)
                                  ORDER BY times_seen DESC, spelling) AS pick
        FROM spellings
    )
    SELECT spelling FROM ranked WHERE pick = 1;

    -- 2. job roles (a role always belongs to one department)
    INSERT INTO job_roles (department_id, job_role_name)
    WITH all_roles AS (
        SELECT TRIM(department) AS dept, TRIM(job_role) AS raw_role FROM gf_staging.stg_employees
        UNION ALL
        SELECT TRIM(department), TRIM(job_role) FROM gf_staging.stg_employee_history
    ),
    spellings AS (
        SELECT dept, raw_role COLLATE utf8mb4_bin AS spelling, COUNT(*) AS times_seen
        FROM all_roles
        WHERE raw_role <> ''
        GROUP BY dept, raw_role COLLATE utf8mb4_bin
    ),
    ranked AS (
        SELECT d.department_id, s.spelling,
               ROW_NUMBER() OVER (PARTITION BY d.department_id, LOWER(s.spelling)
                                  ORDER BY s.times_seen DESC, s.spelling) AS pick
        FROM spellings s
        JOIN departments d ON d.department_name = s.dept
    )
    SELECT department_id, spelling FROM ranked WHERE pick = 1;

    -- 3. employees: one row per employee_id, the last staged copy wins
    INSERT INTO employees (
        employee_id, first_name, last_name, email, gender, age, marital_status, city,
        education, education_field, business_travel, distance_from_home,
        job_role_id, job_level, monthly_income, over_time, stock_option_level,
        job_involvement, relationship_satisfaction, work_life_balance,
        num_companies_worked, total_working_years, training_times_last_year,
        hire_date, exit_date, source_employee_number
    )
    WITH numbered_copies AS (
        SELECT s.*,
               ROW_NUMBER() OVER (PARTITION BY s.employee_id ORDER BY s.stg_row_id DESC) AS copy_no
        FROM gf_staging.stg_employees s
        WHERE s.employee_id IS NOT NULL
    )
    SELECT c.employee_id,
           TRIM(c.first_name),
           TRIM(c.last_name),
           LOWER(TRIM(c.email)),
           TRIM(c.gender),
           c.age,
           NULLIF(TRIM(c.marital_status), ''),
           NULLIF(TRIM(c.city), ''),
           c.education,
           NULLIF(TRIM(c.education_field), ''),
           TRIM(c.business_travel),
           c.distance_from_home,
           r.job_role_id,
           c.job_level,
           c.monthly_income,
           UPPER(TRIM(c.over_time)) = 'YES',
           COALESCE(c.stock_option_level, 0),
           c.job_involvement,
           c.relationship_satisfaction,
           c.work_life_balance,
           c.num_companies_worked,
           c.total_working_years,
           c.training_times_last_year,
           c.hire_date,
           c.exit_date,
           c.source_employee_number
    FROM numbered_copies c
    JOIN departments d ON d.department_name = TRIM(c.department)
    JOIN job_roles r   ON r.department_id = d.department_id AND r.job_role_name = TRIM(c.job_role)
    WHERE c.copy_no = 1
      AND c.email IS NOT NULL
      AND c.hire_date IS NOT NULL
      AND c.age BETWEEN 18 AND 70
      AND c.job_level BETWEEN 1 AND 5
      AND c.monthly_income > 0;

    -- 4. job history
    INSERT INTO employee_role_history (
        employee_id, job_role_id, job_level, monthly_income, valid_from, valid_to, change_reason
    )
    WITH cleaned AS (
        SELECT h.employee_id, r.job_role_id, h.job_level, h.monthly_income, h.valid_from,
               LOWER(TRIM(h.change_reason)) AS change_reason,
               ROW_NUMBER() OVER (PARTITION BY h.employee_id, h.valid_from
                                  ORDER BY h.stg_row_id DESC) AS copy_no
        FROM gf_staging.stg_employee_history h
        JOIN employees e   ON e.employee_id = h.employee_id
        JOIN departments d ON d.department_name = TRIM(h.department)
        JOIN job_roles r   ON r.department_id = d.department_id AND r.job_role_name = TRIM(h.job_role)
        WHERE h.valid_from IS NOT NULL
          AND h.job_level BETWEEN 1 AND 5
          AND h.monthly_income > 0
    ),
    compared AS (
        -- look at the previous version of the same employee
        SELECT c.*,
               LAG(job_role_id)    OVER w AS prev_role,
               LAG(job_level)      OVER w AS prev_level,
               LAG(monthly_income) OVER w AS prev_income
        FROM cleaned c
        WHERE copy_no = 1
        WINDOW w AS (PARTITION BY employee_id ORDER BY valid_from)
    ),
    real_changes AS (
        -- the first row always stays; later rows only if something actually changed
        SELECT * FROM compared
        WHERE prev_role IS NULL
           OR prev_role <> job_role_id
           OR prev_level <> job_level
           OR prev_income <> monthly_income
    )
    SELECT employee_id, job_role_id, job_level, monthly_income, valid_from,
           LEAD(valid_from) OVER (PARTITION BY employee_id ORDER BY valid_from) - INTERVAL 1 DAY,
           change_reason
    FROM real_changes;

    -- anyone without history gets a single starting row from their current job
    INSERT INTO employee_role_history (
        employee_id, job_role_id, job_level, monthly_income, valid_from, valid_to, change_reason
    )
    SELECT e.employee_id, e.job_role_id, e.job_level, e.monthly_income, e.hire_date, NULL, 'hire'
    FROM employees e
    WHERE NOT EXISTS (SELECT 1 FROM employee_role_history h WHERE h.employee_id = e.employee_id);

    -- 5. projects
    INSERT INTO projects (project_id, project_name, department_id, status, start_date, end_date)
    WITH numbered_copies AS (
        SELECT p.*,
               ROW_NUMBER() OVER (PARTITION BY p.project_id ORDER BY p.stg_row_id DESC) AS copy_no
        FROM gf_staging.stg_projects p
        WHERE p.project_id IS NOT NULL
    )
    SELECT c.project_id, TRIM(c.project_name), d.department_id, TRIM(c.status), c.start_date, c.end_date
    FROM numbered_copies c
    JOIN departments d ON d.department_name = TRIM(c.department)
    WHERE c.copy_no = 1
      AND TRIM(c.status) IN ('Active', 'On Hold', 'Completed')
      AND c.start_date IS NOT NULL;

    -- 6. project assignments (only for employees and projects that made it in)
    INSERT INTO project_assignments (
        assignment_id, employee_id, project_id, project_role, allocation_pct, start_date, end_date
    )
    WITH numbered_copies AS (
        SELECT a.*,
               ROW_NUMBER() OVER (PARTITION BY a.employee_id, a.project_id, a.start_date
                                  ORDER BY a.stg_row_id DESC) AS copy_no
        FROM gf_staging.stg_project_assignments a
    )
    SELECT c.assignment_id, c.employee_id, c.project_id, TRIM(c.project_role),
           c.allocation_pct, c.start_date, c.end_date
    FROM numbered_copies c
    JOIN employees e ON e.employee_id = c.employee_id
    JOIN projects p  ON p.project_id = c.project_id
    WHERE c.copy_no = 1
      AND c.allocation_pct BETWEEN 1 AND 100
      AND c.start_date IS NOT NULL;

    -- 7. performance reviews
    INSERT INTO performance_reviews (
        review_id, employee_id, project_id, review_date, review_cycle, performance_rating,
        review_score, job_satisfaction, environment_satisfaction, salary_hike_pct
    )
    WITH numbered_copies AS (
        SELECT r.*,
               ROW_NUMBER() OVER (PARTITION BY r.employee_id, r.review_date
                                  ORDER BY r.stg_row_id DESC) AS copy_no
        FROM gf_staging.stg_performance_reviews r
        WHERE r.review_id IS NOT NULL
    )
    SELECT c.review_id, c.employee_id,
           p.project_id,                       -- NULL when the project is unknown
           c.review_date, TRIM(c.review_cycle), c.performance_rating,
           ROUND(c.review_score, 1), c.job_satisfaction, c.environment_satisfaction,
           COALESCE(c.salary_hike_pct, 0)
    FROM numbered_copies c
    JOIN employees e     ON e.employee_id = c.employee_id
    LEFT JOIN projects p ON p.project_id = c.project_id
    WHERE c.copy_no = 1
      AND c.review_date IS NOT NULL
      AND c.performance_rating BETWEEN 1 AND 5
      AND c.review_score BETWEEN 0 AND 100;

    COMMIT;

    -- how much made it through cleaning
    SELECT 'employees' AS table_name,
           (SELECT COUNT(*) FROM gf_staging.stg_employees) AS staged_rows,
           (SELECT COUNT(*) FROM employees) AS loaded_rows
    UNION ALL
    SELECT 'employee_role_history',
           (SELECT COUNT(*) FROM gf_staging.stg_employee_history),
           (SELECT COUNT(*) FROM employee_role_history)
    UNION ALL
    SELECT 'projects',
           (SELECT COUNT(*) FROM gf_staging.stg_projects),
           (SELECT COUNT(*) FROM projects)
    UNION ALL
    SELECT 'project_assignments',
           (SELECT COUNT(*) FROM gf_staging.stg_project_assignments),
           (SELECT COUNT(*) FROM project_assignments)
    UNION ALL
    SELECT 'performance_reviews',
           (SELECT COUNT(*) FROM gf_staging.stg_performance_reviews),
           (SELECT COUNT(*) FROM performance_reviews)
    UNION ALL
    -- for these two, "staged" is the number of different spellings found
    SELECT 'departments',
           (SELECT COUNT(DISTINCT department COLLATE utf8mb4_bin) FROM gf_staging.stg_employees),
           (SELECT COUNT(*) FROM departments)
    UNION ALL
    SELECT 'job_roles',
           (SELECT COUNT(DISTINCT department COLLATE utf8mb4_bin, job_role COLLATE utf8mb4_bin)
              FROM gf_staging.stg_employees),
           (SELECT COUNT(*) FROM job_roles);
END$$

DELIMITER ;
