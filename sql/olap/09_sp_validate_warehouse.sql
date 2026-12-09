-- 09_sp_validate_warehouse.sql
-- Data quality checks for the OLTP load and the warehouse.
-- Every check counts problem rows: after a good ETL run all of them are 0.
--
-- Run:  CALL gf_dw.sp_validate_warehouse();

USE gf_dw;

DROP PROCEDURE IF EXISTS sp_validate_warehouse;

DELIMITER $$

CREATE PROCEDURE sp_validate_warehouse()
BEGIN
    -- OLTP: the open history row must match the employee's current job
    SELECT 'OLTP: current history row differs from employees' AS check_name,
           COUNT(*) AS problems
    FROM gf_oltp.employees e
    JOIN gf_oltp.employee_role_history h
      ON h.employee_id = e.employee_id AND h.valid_to IS NULL
    WHERE h.job_role_id <> e.job_role_id
       OR h.job_level <> e.job_level
       OR h.monthly_income <> e.monthly_income

    UNION ALL
    -- OLTP: nobody may be booked for more than 100% across their projects
    -- (counted for assignments that are running at the same time as each other)
    SELECT 'OLTP: employees allocated over 100%', COUNT(DISTINCT a.employee_id)
    FROM gf_oltp.project_assignments a
    JOIN gf_oltp.project_assignments b
      ON b.employee_id = a.employee_id
     AND b.assignment_id <> a.assignment_id
     AND b.start_date <= COALESCE(a.end_date, DATE '9999-12-31')
     AND a.start_date <= COALESCE(b.end_date, DATE '9999-12-31')
    WHERE a.allocation_pct + b.allocation_pct > 100

    UNION ALL
    -- SCD2: exactly one current row per employee
    SELECT 'SCD2: employees without exactly one current row', COUNT(*)
    FROM (
        SELECT employee_id FROM dim_employee
        GROUP BY employee_id
        HAVING SUM(is_current) <> 1
    ) AS bad

    UNION ALL
    -- SCD2: each version must end the day before the next one starts
    SELECT 'SCD2: gaps or overlaps between versions', COUNT(*)
    FROM (
        SELECT end_date,
               LEAD(start_date) OVER (PARTITION BY employee_id ORDER BY start_date) AS next_start
        FROM dim_employee
    ) AS v
    WHERE next_start IS NOT NULL
      AND next_start <> end_date + INTERVAL 1 DAY

    UNION ALL
    -- SCD2: is_current = 1 exactly when end_date is the open-ended 9999-12-31
    SELECT 'SCD2: is_current does not match end_date', COUNT(*)
    FROM dim_employee
    WHERE (is_current = 1) <> (end_date = DATE '9999-12-31')

    UNION ALL
    -- SCD2: current dimension row = what OLTP says today
    SELECT 'SCD2: current version differs from OLTP', COUNT(*)
    FROM dim_employee d
    JOIN gf_oltp.employees e    ON e.employee_id = d.employee_id
    JOIN gf_oltp.job_roles r    ON r.job_role_id = e.job_role_id
    JOIN gf_oltp.departments dp ON dp.department_id = r.department_id
    WHERE d.is_current = 1
      AND (d.department_name <> dp.department_name
           OR d.job_role <> r.job_role_name
           OR d.job_level <> e.job_level
           OR d.monthly_income <> e.monthly_income)

    UNION ALL
    -- fact: every OLTP review must be in the fact table
    SELECT 'Fact: OLTP reviews missing from fact table', COUNT(*)
    FROM gf_oltp.performance_reviews r
    LEFT JOIN fact_performance_reviews f ON f.review_id = r.review_id
    WHERE f.review_key IS NULL

    UNION ALL
    -- fact: the linked employee version must be valid on the review date
    SELECT 'Fact: review linked to the wrong employee version', COUNT(*)
    FROM fact_performance_reviews f
    JOIN dim_employee d ON d.employee_key = f.employee_key
    JOIN dim_date dt    ON dt.date_key = f.review_date_key
    WHERE dt.full_date NOT BETWEEN d.start_date AND d.end_date

    UNION ALL
    -- fact: each fact row must still describe the same OLTP review
    -- (catches a warehouse left over from an older OLTP load)
    SELECT 'Fact: row does not match its OLTP review', COUNT(*)
    FROM fact_performance_reviews f
    JOIN dim_employee d ON d.employee_key = f.employee_key
    JOIN dim_date dt    ON dt.date_key = f.review_date_key
    LEFT JOIN gf_oltp.performance_reviews r ON r.review_id = f.review_id
    WHERE r.review_id IS NULL
       OR r.employee_id <> d.employee_id
       OR r.review_date <> dt.full_date

    UNION ALL
    -- SCD2: every dimension row must come from an OLTP history row
    SELECT 'SCD2: dimension version not found in OLTP history', COUNT(*)
    FROM dim_employee d
    LEFT JOIN gf_oltp.employee_role_history h
      ON h.employee_id = d.employee_id AND h.valid_from = d.start_date
    WHERE h.history_id IS NULL

    UNION ALL
    -- fact: department_key must agree with the department on that version
    SELECT 'Fact: department differs from employee version', COUNT(*)
    FROM fact_performance_reviews f
    JOIN dim_employee d    ON d.employee_key = f.employee_key
    JOIN dim_department dp ON dp.department_key = f.department_key
    WHERE dp.department_name <> d.department_name;
END$$

DELIMITER ;
