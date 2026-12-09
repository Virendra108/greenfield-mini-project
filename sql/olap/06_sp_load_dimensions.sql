-- 06_sp_load_dimensions.sql
-- Stored procedures that copy gf_oltp into the dimension tables of gf_dw.
--
--   sp_load_dim_department()        Type 1: insert new, overwrite changed names
--   sp_load_dim_project()           Type 1: insert new, overwrite changed details
--   sp_load_dim_employee(emp_id)    SCD Type 2, see below. NULL = all employees
--
-- How sp_load_dim_employee works
--   Source: gf_oltp.employee_role_history. Each history row is one job version
--   (department, role, level, income). A version is identified by
--   (employee_id, start_date).
--     a) build the versions in a temp table; end_date comes from the next
--        version's start (LEAD), or 9999-12-31 for the open one
--     b) EXPIRE: a dimension row whose version has now ended gets its end_date
--        and is_current = 0
--     c) INSERT: versions not in the dimension yet are added with a new
--        surrogate key and is_current = 1 if open
--     d) TYPE 1: name, gender etc. are overwritten on every version
--   Running it twice changes nothing the second time.
--
--   When the app transfers someone, it closes their history row, adds a new
--   one and then calls sp_load_dim_employee(that_id): step b closes the old
--   dimension row and step c adds the new one.

USE gf_dw;

DROP PROCEDURE IF EXISTS sp_load_dim_department;
DROP PROCEDURE IF EXISTS sp_load_dim_project;
DROP PROCEDURE IF EXISTS sp_load_dim_employee;

DELIMITER $$

CREATE PROCEDURE sp_load_dim_department()
BEGIN
    INSERT INTO dim_department (department_id, department_name)
    SELECT src.department_id, src.department_name
    FROM (SELECT department_id, department_name FROM gf_oltp.departments) AS src
    ON DUPLICATE KEY UPDATE department_name = src.department_name;

    SELECT COUNT(*) AS departments_in_dim FROM dim_department;
END$$


CREATE PROCEDURE sp_load_dim_project()
BEGIN
    INSERT INTO dim_project (project_id, project_name, department_name, status, start_date, end_date)
    SELECT src.project_id, src.project_name, src.department_name, src.status, src.start_date, src.end_date
    FROM (
        SELECT p.project_id, p.project_name, d.department_name, p.status, p.start_date, p.end_date
        FROM gf_oltp.projects p
        JOIN gf_oltp.departments d ON d.department_id = p.department_id
    ) AS src
    ON DUPLICATE KEY UPDATE
        project_name    = src.project_name,
        department_name = src.department_name,
        status          = src.status,
        start_date      = src.start_date,
        end_date        = src.end_date;

    -- the "No Project" row (key 0) is not counted
    SELECT COUNT(*) AS projects_in_dim FROM dim_project WHERE project_key <> 0;
END$$


CREATE PROCEDURE sp_load_dim_employee(IN p_employee_id INT)
BEGIN
    DECLARE v_expired INT DEFAULT 0;
    DECLARE v_added   INT DEFAULT 0;
    DECLARE v_type1   INT DEFAULT 0;

    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        DROP TEMPORARY TABLE IF EXISTS tmp_employee_versions;
        RESIGNAL;
    END;

    -- a) every job version from OLTP, with readable names and its date range
    DROP TEMPORARY TABLE IF EXISTS tmp_employee_versions;
    CREATE TEMPORARY TABLE tmp_employee_versions (
        employee_id      INT          NOT NULL,
        department_name  VARCHAR(60)  NOT NULL,
        job_role         VARCHAR(60)  NOT NULL,
        job_level        TINYINT      NOT NULL,
        monthly_income   INT          NOT NULL,
        start_date       DATE         NOT NULL,
        end_date         DATE         NOT NULL,
        PRIMARY KEY (employee_id, start_date)
    );

    INSERT INTO tmp_employee_versions
    WITH source_versions AS (
        SELECT h.employee_id, d.department_name, r.job_role_name AS job_role,
               h.job_level, h.monthly_income, h.valid_from AS start_date
        FROM gf_oltp.employee_role_history h
        JOIN gf_oltp.job_roles r   ON r.job_role_id = h.job_role_id
        JOIN gf_oltp.departments d ON d.department_id = r.department_id
        WHERE p_employee_id IS NULL OR h.employee_id = p_employee_id
    )
    SELECT employee_id, department_name, job_role, job_level, monthly_income, start_date,
           COALESCE(
               LEAD(start_date) OVER (PARTITION BY employee_id ORDER BY start_date) - INTERVAL 1 DAY,
               DATE '9999-12-31'
           ) AS end_date
    FROM source_versions;

    START TRANSACTION;

    -- b) close versions that have ended since the last load
    UPDATE dim_employee d
    JOIN tmp_employee_versions t
      ON t.employee_id = d.employee_id AND t.start_date = d.start_date
    SET d.end_date   = t.end_date,
        d.is_current = (t.end_date = DATE '9999-12-31')
    WHERE d.end_date <> t.end_date;
    SET v_expired = ROW_COUNT();

    -- c) add versions the dimension has not seen yet (each gets a new employee_key)
    INSERT INTO dim_employee (
        employee_id, full_name, gender, education_field, marital_status, hire_date, exit_date,
        department_name, job_role, job_level, monthly_income, start_date, end_date, is_current
    )
    SELECT t.employee_id,
           CONCAT(e.first_name, ' ', e.last_name),
           e.gender, e.education_field, e.marital_status, e.hire_date, e.exit_date,
           t.department_name, t.job_role, t.job_level, t.monthly_income,
           t.start_date, t.end_date,
           (t.end_date = DATE '9999-12-31')
    FROM tmp_employee_versions t
    JOIN gf_oltp.employees e ON e.employee_id = t.employee_id
    LEFT JOIN dim_employee d
      ON d.employee_id = t.employee_id AND d.start_date = t.start_date
    WHERE d.employee_key IS NULL;
    SET v_added = ROW_COUNT();

    -- d) Type 1 columns: overwrite on all versions, only where something differs
    UPDATE dim_employee d
    JOIN gf_oltp.employees e ON e.employee_id = d.employee_id
    SET d.full_name       = CONCAT(e.first_name, ' ', e.last_name),
        d.gender          = e.gender,
        d.education_field = e.education_field,
        d.marital_status  = e.marital_status,
        d.hire_date       = e.hire_date,
        d.exit_date       = e.exit_date
    WHERE (p_employee_id IS NULL OR d.employee_id = p_employee_id)
      AND NOT (    d.full_name       <=> CONCAT(e.first_name, ' ', e.last_name)
               AND d.gender          <=> e.gender
               AND d.education_field <=> e.education_field
               AND d.marital_status  <=> e.marital_status
               AND d.hire_date       <=> e.hire_date
               AND d.exit_date       <=> e.exit_date);
    SET v_type1 = ROW_COUNT();

    COMMIT;
    DROP TEMPORARY TABLE IF EXISTS tmp_employee_versions;

    SELECT v_expired AS versions_closed,
           v_added   AS versions_added,
           v_type1   AS type1_rows_updated;
END$$

DELIMITER ;
