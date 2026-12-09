-- 03_create_dw.sql
-- Star schema for reporting (gf_dw).
--
--                    dim_date
--                       |
--   dim_employee --- fact_performance_reviews --- dim_project
--                       |
--                 dim_department
--
-- Fact grain: one row per performance review.
--
-- Every dimension has its own surrogate key (*_key, AUTO_INCREMENT), separate
-- from the business id that comes from gf_oltp (*_id). Facts only point to
-- surrogate keys.
--
-- dim_employee is a Slowly Changing Dimension Type 2:
--   * a change to department, job_role, job_level or monthly_income closes the
--     current row (end_date = day before the change, is_current = 0) and adds a
--     new row with a new employee_key (start_date = change date, is_current = 1)
--   * the open row has end_date = 9999-12-31, so "date BETWEEN start_date AND
--     end_date" always finds exactly one version
--   * name, gender etc. are simply overwritten (Type 1)
--
-- Loading is done by stored procedures in Phase 2.
-- Re-running this script drops and recreates the tables (all warehouse data is lost).

USE gf_dw;

DROP TABLE IF EXISTS fact_performance_reviews;
DROP TABLE IF EXISTS dim_employee;
DROP TABLE IF EXISTS dim_project;
DROP TABLE IF EXISTS dim_department;
DROP TABLE IF EXISTS dim_date;


-- calendar dimension, key is the date written as a number: 2024-06-15 -> 20240615
CREATE TABLE dim_date (
    date_key        INT          NOT NULL,
    full_date       DATE         NOT NULL,
    day_of_month    TINYINT      NOT NULL,
    day_name        VARCHAR(10)  NOT NULL,
    month_number    TINYINT      NOT NULL,
    month_name      VARCHAR(10)  NOT NULL,
    quarter_number  TINYINT      NOT NULL,
    half_year       CHAR(2)      NOT NULL,    -- H1 / H2, lines up with review cycles
    year_number     SMALLINT     NOT NULL,
    is_weekend      BOOLEAN      NOT NULL,
    PRIMARY KEY (date_key),
    CONSTRAINT uq_dim_date_full_date UNIQUE (full_date)
) ENGINE = InnoDB;


CREATE TABLE dim_department (
    department_key   INT          NOT NULL AUTO_INCREMENT,
    department_id    INT          NOT NULL,   -- business key from gf_oltp
    department_name  VARCHAR(60)  NOT NULL,
    loaded_at        TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (department_key),
    CONSTRAINT uq_dim_department_id UNIQUE (department_id)
) ENGINE = InnoDB;


CREATE TABLE dim_project (
    project_key      INT           NOT NULL AUTO_INCREMENT,
    project_id       INT           NULL,      -- NULL only for the "No Project" row
    project_name     VARCHAR(120)  NOT NULL,
    department_name  VARCHAR(60)   NULL,
    status           VARCHAR(20)   NULL,
    start_date       DATE          NULL,
    end_date         DATE          NULL,
    loaded_at        TIMESTAMP     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (project_key),
    CONSTRAINT uq_dim_project_id UNIQUE (project_id)
) ENGINE = InnoDB;

-- reviews written while the employee was not on any project point here,
-- so the fact table never needs a NULL project_key.
-- NO_AUTO_VALUE_ON_ZERO lets us store key 0 in an AUTO_INCREMENT column.
SET @saved_sql_mode = @@SESSION.sql_mode;
SET SESSION sql_mode = CONCAT(@@SESSION.sql_mode, ',NO_AUTO_VALUE_ON_ZERO');
INSERT INTO dim_project (project_key, project_id, project_name, department_name, status)
VALUES (0, NULL, 'No Project', NULL, 'N/A');
SET SESSION sql_mode = @saved_sql_mode;


CREATE TABLE dim_employee (
    employee_key     INT           NOT NULL AUTO_INCREMENT,  -- surrogate key, one per version
    employee_id      INT           NOT NULL,                 -- business key, repeats across versions

    -- Type 1 attributes (overwritten in place)
    full_name        VARCHAR(130)  NOT NULL,
    gender           VARCHAR(10)   NOT NULL,
    education_field  VARCHAR(40)   NULL,
    marital_status   VARCHAR(10)   NULL,
    hire_date        DATE          NOT NULL,
    exit_date        DATE          NULL,

    -- Type 2 attributes (a change creates a new version)
    department_name  VARCHAR(60)   NOT NULL,
    job_role         VARCHAR(60)   NOT NULL,
    job_level        TINYINT       NOT NULL,
    monthly_income   INT           NOT NULL,

    -- SCD2 housekeeping
    start_date       DATE          NOT NULL,
    end_date         DATE          NOT NULL DEFAULT '9999-12-31',
    is_current       TINYINT(1)    NOT NULL DEFAULT 1,
    loaded_at        TIMESTAMP     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,

    PRIMARY KEY (employee_key),
    CONSTRAINT uq_dim_employee_version UNIQUE (employee_id, start_date),
    CONSTRAINT chk_dim_employee_current CHECK (is_current IN (0, 1)),
    CONSTRAINT chk_dim_employee_dates   CHECK (end_date >= start_date)
) ENGINE = InnoDB;

-- "give me the current row" and "which version was valid on date X"
CREATE INDEX ix_dim_employee_current ON dim_employee (employee_id, is_current);
CREATE INDEX ix_dim_employee_range   ON dim_employee (employee_id, start_date, end_date);


CREATE TABLE fact_performance_reviews (
    review_key                BIGINT        NOT NULL AUTO_INCREMENT,
    review_id                 INT           NOT NULL,   -- degenerate dimension, stops double loads

    employee_key              INT           NOT NULL,   -- version valid on the review date
    department_key            INT           NOT NULL,   -- department at review time
    project_key               INT           NOT NULL DEFAULT 0,
    review_date_key           INT           NOT NULL,

    review_cycle              VARCHAR(10)   NOT NULL,

    -- measures
    performance_rating        TINYINT       NOT NULL,
    review_score              DECIMAL(5,1)  NOT NULL,
    job_satisfaction          TINYINT       NOT NULL,
    environment_satisfaction  TINYINT       NOT NULL,
    salary_hike_pct           DECIMAL(5,2)  NOT NULL,
    monthly_income_at_review  INT           NOT NULL,
    loaded_at                 TIMESTAMP     NOT NULL DEFAULT CURRENT_TIMESTAMP,

    PRIMARY KEY (review_key),
    CONSTRAINT uq_fact_review_id UNIQUE (review_id),
    CONSTRAINT fk_fact_employee
        FOREIGN KEY (employee_key)    REFERENCES dim_employee (employee_key),
    CONSTRAINT fk_fact_department
        FOREIGN KEY (department_key)  REFERENCES dim_department (department_key),
    CONSTRAINT fk_fact_project
        FOREIGN KEY (project_key)     REFERENCES dim_project (project_key),
    CONSTRAINT fk_fact_date
        FOREIGN KEY (review_date_key) REFERENCES dim_date (date_key),

    CONSTRAINT chk_fact_rating CHECK (performance_rating BETWEEN 1 AND 5),
    CONSTRAINT chk_fact_score  CHECK (review_score BETWEEN 0 AND 100)
) ENGINE = InnoDB;


SHOW TABLES;
