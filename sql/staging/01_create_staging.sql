-- 01_create_staging.sql
-- Landing tables for the synthesized CSV files (data/processed/*.csv).
--
-- Staging keeps the data exactly as it arrives: no primary keys on the
-- business columns, no foreign keys, no NOT NULL and no CHECK rules.
-- Duplicates, blanks and messy text are expected here and get cleaned on the
-- way into gf_oltp. Column names match the CSV headers one to one.
--
-- Every table gets:
--   stg_row_id  - surrogate row number, used later to keep the latest duplicate
--   loaded_at   - when the row was loaded
--
-- Re-running this script drops and recreates the tables (all staged data is lost).

USE gf_staging;

DROP TABLE IF EXISTS stg_employees;
DROP TABLE IF EXISTS stg_employee_history;
DROP TABLE IF EXISTS stg_projects;
DROP TABLE IF EXISTS stg_project_assignments;
DROP TABLE IF EXISTS stg_performance_reviews;


-- employees.csv : ~101k rows (100k employees + ~1% duplicates)
CREATE TABLE stg_employees (
    stg_row_id                  BIGINT       NOT NULL AUTO_INCREMENT,
    employee_id                 INT,
    first_name                  VARCHAR(100),
    last_name                   VARCHAR(100),
    email                       VARCHAR(150),
    city                        VARCHAR(100),
    age                         INT,
    attrition                   VARCHAR(10),
    business_travel             VARCHAR(50),
    daily_rate                  INT,
    department                  VARCHAR(100),
    distance_from_home          INT,
    education                   INT,
    education_field             VARCHAR(100),
    source_employee_number      INT,
    environment_satisfaction    INT,
    gender                      VARCHAR(20),
    hourly_rate                 INT,
    job_involvement             INT,
    job_level                   INT,
    job_role                    VARCHAR(100),
    job_satisfaction            INT,
    marital_status              VARCHAR(50),
    monthly_income              INT,
    monthly_rate                INT,
    num_companies_worked        INT,
    over_time                   VARCHAR(10),
    percent_salary_hike         INT,
    performance_rating          INT,
    relationship_satisfaction   INT,
    stock_option_level          INT,
    total_working_years         INT,
    training_times_last_year    INT,
    work_life_balance           INT,
    years_at_company            INT,
    years_in_current_role       INT,
    years_since_last_promotion  INT,
    years_with_curr_manager     INT,
    hire_date                   DATE,
    exit_date                   DATE,
    loaded_at                   TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (stg_row_id)
) ENGINE = InnoDB;


-- employee_history.csv : ~132k rows, one row per job version (SCD2 source)
CREATE TABLE stg_employee_history (
    stg_row_id      BIGINT       NOT NULL AUTO_INCREMENT,
    history_id      INT,
    employee_id     INT,
    department      VARCHAR(100),
    job_role        VARCHAR(100),
    job_level       INT,
    monthly_income  INT,
    valid_from      DATE,
    valid_to        DATE,
    change_reason   VARCHAR(50),
    loaded_at       TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (stg_row_id)
) ENGINE = InnoDB;


-- projects.csv : 500 rows
CREATE TABLE stg_projects (
    stg_row_id      BIGINT       NOT NULL AUTO_INCREMENT,
    project_id      INT,
    project_name    VARCHAR(150),
    department      VARCHAR(100),
    status          VARCHAR(30),
    start_date      DATE,
    end_date        DATE,
    loaded_at       TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (stg_row_id)
) ENGINE = InnoDB;


-- project_assignments.csv : ~90k rows
CREATE TABLE stg_project_assignments (
    stg_row_id      BIGINT       NOT NULL AUTO_INCREMENT,
    assignment_id   INT,
    employee_id     INT,
    project_id      INT,
    project_role    VARCHAR(50),
    allocation_pct  INT,
    start_date      DATE,
    end_date        DATE,
    loaded_at       TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (stg_row_id)
) ENGINE = InnoDB;


-- performance_reviews.csv : ~210k rows
CREATE TABLE stg_performance_reviews (
    stg_row_id                BIGINT        NOT NULL AUTO_INCREMENT,
    review_id                 INT,
    employee_id               INT,
    project_id                INT,
    review_date               DATE,
    review_cycle              VARCHAR(20),
    performance_rating        INT,
    review_score              DECIMAL(6,2),
    job_satisfaction          INT,
    environment_satisfaction  INT,
    salary_hike_pct           DECIMAL(6,2),
    loaded_at                 TIMESTAMP     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (stg_row_id)
) ENGINE = InnoDB;


SHOW TABLES;
