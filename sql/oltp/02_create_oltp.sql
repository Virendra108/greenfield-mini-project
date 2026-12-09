-- 02_create_oltp.sql
-- Normalized (3NF) database behind the Streamlit app.
--
-- 7 tables:
--   departments, job_roles, employees, employee_role_history,
--   projects, project_assignments, performance_reviews
--
-- Design notes
--   * A job role belongs to one department (job_roles.department_id). Employees
--     and history rows only store job_role_id, so an employee's department is
--     always derived from the role. This makes "Sales Executive in R&D"
--     impossible and avoids storing the department twice.
--   * "Manager" exists in several departments, so it appears once per department.
--   * Attrition is not stored as a Yes/No flag: an employee has left when
--     exit_date is filled in.
--   * Values that can be derived (years_at_company from hire_date, rates that
--     IBM generated randomly) are not stored.
--   * Business rules are CHECK constraints: job level 1-5, rating 1-5,
--     allocation 1-100%, satisfaction 1-4, end dates after start dates.
--     "Total allocation per employee <= 100%" spans many rows, so it is
--     enforced by the application / load procedure, not by a CHECK.
--
-- Re-running this script drops and recreates the tables (all OLTP data is lost).

USE gf_oltp;

-- children first, so foreign keys don't block the drops
DROP TABLE IF EXISTS performance_reviews;
DROP TABLE IF EXISTS project_assignments;
DROP TABLE IF EXISTS projects;
DROP TABLE IF EXISTS employee_role_history;
DROP TABLE IF EXISTS employees;
DROP TABLE IF EXISTS job_roles;
DROP TABLE IF EXISTS departments;


CREATE TABLE departments (
    department_id    INT          NOT NULL AUTO_INCREMENT,
    department_name  VARCHAR(60)  NOT NULL,
    created_at       TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (department_id),
    CONSTRAINT uq_departments_name UNIQUE (department_name)
) ENGINE = InnoDB;


CREATE TABLE job_roles (
    job_role_id      INT          NOT NULL AUTO_INCREMENT,
    department_id    INT          NOT NULL,
    job_role_name    VARCHAR(60)  NOT NULL,
    created_at       TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (job_role_id),
    CONSTRAINT uq_job_roles_dept_name UNIQUE (department_id, job_role_name),
    CONSTRAINT fk_job_roles_department
        FOREIGN KEY (department_id) REFERENCES departments (department_id)
) ENGINE = InnoDB;


CREATE TABLE employees (
    -- keeps the id from the source data; new hires from the app continue
    -- from the highest existing id thanks to AUTO_INCREMENT
    employee_id               INT           NOT NULL AUTO_INCREMENT,
    first_name                VARCHAR(60)   NOT NULL,
    last_name                 VARCHAR(60)   NOT NULL,
    email                     VARCHAR(150)  NOT NULL,
    gender                    VARCHAR(10)   NOT NULL,
    age                       TINYINT       NOT NULL,
    marital_status            VARCHAR(10)   NULL,
    city                      VARCHAR(80)   NULL,
    education                 TINYINT       NOT NULL,   -- 1 Below College ... 5 Doctor
    education_field           VARCHAR(40)   NULL,
    business_travel           VARCHAR(20)   NOT NULL,
    distance_from_home        TINYINT       NULL,

    -- current job; full history lives in employee_role_history
    job_role_id               INT           NOT NULL,
    job_level                 TINYINT       NOT NULL,
    monthly_income            INT           NOT NULL,
    over_time                 BOOLEAN       NOT NULL DEFAULT FALSE,
    stock_option_level        TINYINT       NOT NULL DEFAULT 0,

    -- profile / survey values from the IBM snapshot (used for attrition risk)
    job_involvement           TINYINT       NOT NULL,
    relationship_satisfaction TINYINT       NOT NULL,
    work_life_balance         TINYINT       NOT NULL,
    num_companies_worked      TINYINT       NOT NULL,
    total_working_years       TINYINT       NOT NULL,
    training_times_last_year  TINYINT       NOT NULL,

    hire_date                 DATE          NOT NULL,
    exit_date                 DATE          NULL,       -- NULL = still employed
    source_employee_number    INT           NULL,       -- IBM row this profile came from
    created_at                TIMESTAMP     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at                TIMESTAMP     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,

    PRIMARY KEY (employee_id),
    CONSTRAINT uq_employees_email UNIQUE (email),
    CONSTRAINT fk_employees_job_role
        FOREIGN KEY (job_role_id) REFERENCES job_roles (job_role_id),

    CONSTRAINT chk_employees_gender       CHECK (gender IN ('Male', 'Female')),
    CONSTRAINT chk_employees_age          CHECK (age BETWEEN 18 AND 70),
    CONSTRAINT chk_employees_education    CHECK (education BETWEEN 1 AND 5),
    CONSTRAINT chk_employees_job_level    CHECK (job_level BETWEEN 1 AND 5),
    CONSTRAINT chk_employees_income       CHECK (monthly_income > 0),
    CONSTRAINT chk_employees_stock        CHECK (stock_option_level BETWEEN 0 AND 3),
    CONSTRAINT chk_employees_involvement  CHECK (job_involvement BETWEEN 1 AND 4),
    CONSTRAINT chk_employees_relationship CHECK (relationship_satisfaction BETWEEN 1 AND 4),
    CONSTRAINT chk_employees_wlb          CHECK (work_life_balance BETWEEN 1 AND 4),
    CONSTRAINT chk_employees_exit_date    CHECK (exit_date IS NULL OR exit_date >= hire_date)
) ENGINE = InnoDB;

CREATE INDEX ix_employees_name ON employees (last_name, first_name);


-- one row per job version; the open row (valid_to IS NULL) is the current one.
-- This is the source the warehouse uses to build SCD Type 2 rows.
CREATE TABLE employee_role_history (
    history_id       INT          NOT NULL AUTO_INCREMENT,
    employee_id      INT          NOT NULL,
    job_role_id      INT          NOT NULL,
    job_level        TINYINT      NOT NULL,
    monthly_income   INT          NOT NULL,
    valid_from       DATE         NOT NULL,
    valid_to         DATE         NULL,
    change_reason    VARCHAR(30)  NOT NULL,
    created_at       TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP,

    PRIMARY KEY (history_id),
    CONSTRAINT uq_role_history_version UNIQUE (employee_id, valid_from),
    CONSTRAINT fk_role_history_employee
        FOREIGN KEY (employee_id) REFERENCES employees (employee_id),
    CONSTRAINT fk_role_history_job_role
        FOREIGN KEY (job_role_id) REFERENCES job_roles (job_role_id),

    CONSTRAINT chk_role_history_level  CHECK (job_level BETWEEN 1 AND 5),
    CONSTRAINT chk_role_history_income CHECK (monthly_income > 0),
    CONSTRAINT chk_role_history_dates  CHECK (valid_to IS NULL OR valid_to >= valid_from),
    CONSTRAINT chk_role_history_reason CHECK (change_reason IN
        ('hire', 'department_transfer', 'promotion', 'salary_revision'))
) ENGINE = InnoDB;


CREATE TABLE projects (
    project_id       INT           NOT NULL AUTO_INCREMENT,
    project_name     VARCHAR(120)  NOT NULL,
    department_id    INT           NOT NULL,   -- owning department
    status           VARCHAR(20)   NOT NULL DEFAULT 'Active',
    start_date       DATE          NOT NULL,
    end_date         DATE          NULL,       -- NULL while the project is open
    created_at       TIMESTAMP     NOT NULL DEFAULT CURRENT_TIMESTAMP,

    PRIMARY KEY (project_id),
    CONSTRAINT uq_projects_name UNIQUE (project_name),
    CONSTRAINT fk_projects_department
        FOREIGN KEY (department_id) REFERENCES departments (department_id),

    CONSTRAINT chk_projects_status CHECK (status IN ('Active', 'On Hold', 'Completed')),
    CONSTRAINT chk_projects_dates  CHECK (end_date IS NULL OR end_date >= start_date)
) ENGINE = InnoDB;


CREATE TABLE project_assignments (
    assignment_id    INT          NOT NULL AUTO_INCREMENT,
    employee_id      INT          NOT NULL,
    project_id       INT          NOT NULL,
    project_role     VARCHAR(40)  NOT NULL,
    allocation_pct   TINYINT      NOT NULL,
    start_date       DATE         NOT NULL,
    end_date         DATE         NULL,
    created_at       TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP,

    PRIMARY KEY (assignment_id),
    CONSTRAINT uq_assignments_emp_project UNIQUE (employee_id, project_id, start_date),
    CONSTRAINT fk_assignments_employee
        FOREIGN KEY (employee_id) REFERENCES employees (employee_id),
    CONSTRAINT fk_assignments_project
        FOREIGN KEY (project_id) REFERENCES projects (project_id),

    CONSTRAINT chk_assignments_allocation CHECK (allocation_pct BETWEEN 1 AND 100),
    CONSTRAINT chk_assignments_dates      CHECK (end_date IS NULL OR end_date >= start_date)
) ENGINE = InnoDB;


CREATE TABLE performance_reviews (
    review_id                 INT           NOT NULL AUTO_INCREMENT,
    employee_id               INT           NOT NULL,
    project_id                INT           NULL,      -- project they were on, if any
    review_date               DATE          NOT NULL,
    review_cycle              VARCHAR(10)   NOT NULL,
    performance_rating        TINYINT       NOT NULL,
    review_score              DECIMAL(5,1)  NOT NULL,
    job_satisfaction          TINYINT       NOT NULL,
    environment_satisfaction  TINYINT       NOT NULL,
    salary_hike_pct           DECIMAL(5,2)  NOT NULL DEFAULT 0,
    created_at                TIMESTAMP     NOT NULL DEFAULT CURRENT_TIMESTAMP,

    PRIMARY KEY (review_id),
    CONSTRAINT uq_reviews_emp_date UNIQUE (employee_id, review_date),
    CONSTRAINT fk_reviews_employee
        FOREIGN KEY (employee_id) REFERENCES employees (employee_id),
    CONSTRAINT fk_reviews_project
        FOREIGN KEY (project_id) REFERENCES projects (project_id),

    CONSTRAINT chk_reviews_cycle        CHECK (review_cycle IN ('Mid-Year', 'Year-End')),
    CONSTRAINT chk_reviews_rating       CHECK (performance_rating BETWEEN 1 AND 5),
    CONSTRAINT chk_reviews_score        CHECK (review_score BETWEEN 0 AND 100),
    CONSTRAINT chk_reviews_job_sat      CHECK (job_satisfaction BETWEEN 1 AND 4),
    CONSTRAINT chk_reviews_env_sat      CHECK (environment_satisfaction BETWEEN 1 AND 4),
    CONSTRAINT chk_reviews_salary_hike  CHECK (salary_hike_pct BETWEEN 0 AND 100)
) ENGINE = InnoDB;

CREATE INDEX ix_reviews_date ON performance_reviews (review_date);


SHOW TABLES;
