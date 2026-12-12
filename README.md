# Greenfield – Enterprise Employee Analytics & Data Warehouse

An end-to-end employee analytics system built for the Rising Stars Greenfield
mini-project. HR and leadership teams use a Streamlit web app to onboard
employees, manage project allocations and reviews, track role/salary history
(SCD Type 2) and explore dashboards built on a star-schema data warehouse.

---

## Architecture

```
 IBM HR CSV (1,470 rows)
        │
        ▼
 Data Synthesizer (pandas + Faker)      ──►  data/processed/*.csv  (100k+ employees,
        │                                     SCD2 history, projects, assignments, reviews)
        ▼
 gf_staging   (raw copies, no constraints)
        │   SQL: CTEs + ROW_NUMBER() de-duplication and cleanup
        ▼
 gf_oltp      (3NF: employees, departments, job_roles, projects,
        │      project_assignments, performance_reviews, employee_role_history)
        │   Stored procedures (SCD2 aware)
        ▼
 gf_dw        (star schema: fact_performance_reviews + dim_employee [SCD2],
        │      dim_department, dim_project, dim_date)
        ▼
 Streamlit app  ──  forms write to gf_oltp, dashboards read from gf_dw
```

## Tech stack

| Layer | Tools |
|---|---|
| Language | Python 3.11+ (OOP) |
| Data synthesis | pandas, NumPy, Faker |
| Database | MySQL 8 (MySQL Workbench) |
| DB access | SQLAlchemy + PyMySQL |
| Web app | Streamlit, Plotly |
| Diagrams | draw.io (`docs/diagrams`) |
| Hosting | Streamlit Community Cloud + Aiven for MySQL (free plans) |

## Project structure

```
├── .streamlit/            Streamlit theme + secrets.toml.example (secrets.toml stays local)
├── app/                   Streamlit entry point, pages and UI helpers
├── data/                  raw IBM CSV (tracked) + generated files (ignored)
├── docs/                  ER diagram, dimensional model, data dictionary, deployment guide
├── scripts/               command-line entry points (generate, load, run SQL/ETL)
├── sql/
│   ├── 00_setup_database.sql   creates the 3 schemas + app user
│   ├── staging/           staging schema DDL
│   ├── oltp/              OLTP DDL + staging → OLTP load
│   └── olap/              warehouse DDL, stored procedures, analytics queries
├── src/greenfield/
│   ├── config/            settings (.env / st.secrets)
│   ├── database/          DatabaseManager singleton (pool of 4, transactions)
│   ├── auth/              password hashing, roles and permissions
│   ├── models/            Employee, Project, PerformanceReview, AppUser entities + validation
│   ├── managers/          data access layer (CRUD + analytics)
│   ├── synthesis/         dataset scaling and SCD2 history generation
│   ├── ingestion/         loaders into the staging schema
│   ├── etl/               SQL script runner + ETL pipeline (calls the procedures)
│   └── utils/             logging and small helpers
└── tests/                 unit and integration tests
```

## Getting started

### 1. Clone and create a virtual environment

```powershell
git clone https://github.com/Virendra108/greenfield-mini-project.git
cd greenfield-mini-project
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Configure the database connection

```powershell
copy .env.example .env
```

Edit `.env` with your MySQL username and password. The three schemas
(`gf_staging`, `gf_oltp`, `gf_dw`) are created by the SQL scripts.

### 3. Generate the synthetic dataset

```powershell
python scripts/generate_dataset.py
```

This reads `data/raw/WA_Fn-UseC_-HR-Employee-Attrition.csv` and writes the
scaled dataset into `data/processed/` in about 30 seconds:

| File | Rows (default seed) | Notes |
|---|---|---|
| `employees.csv` | ~101,000 | 100k employees + ~1% duplicate/dirty rows for the cleaning step |
| `employee_history.csv` | ~132,000 | SCD2 versions: every hire + transfers, promotions, salary revisions for 20% of staff |
| `projects.csv` | 500 | |
| `project_assignments.csv` | ~90,000 | allocation per employee never exceeds 100% |
| `performance_reviews.csv` | ~210,000 | mid-year / year-end reviews, 2021–2025 |

Run `python scripts/generate_dataset.py --help` for options (row count, seed,
output folder). The same seed always gives the same data.

How the synthesizer works (`src/greenfield/synthesis`):

1. `BaseDatasetLoader` reads the IBM file and converts column names to snake_case.
2. `VolumeScaler` resamples the 1,470 real profiles up to 100k, nudges numeric
   values, re-draws some categories and adds Faker names, emails, cities and
   hire/exit dates.
3. `HistoryBuilder` picks ~20% of employees with 2+ years of tenure and walks
   backwards from their current job, undoing 1–3 changes. The latest version
   therefore always matches the employees file.
4. `ActivityBuilder` creates projects, assignments and reviews that respect
   hire and exit dates.
5. `NoiseInjector` adds duplicates, blanks and messy text to the employee file only.

### 4. Create the databases (MySQL Workbench)

Open each file in MySQL Workbench and run it (lightning icon), in this order:

| Order | Script | Run as | Creates |
|---|---|---|---|
| 1 | `sql/00_setup_database.sql` | root | schemas `gf_staging`, `gf_oltp`, `gf_dw` and user `greenfield_app` |
| 2 | `sql/staging/01_create_staging.sql` | root or greenfield_app | 5 staging tables |
| 3 | `sql/oltp/02_create_oltp.sql` | root or greenfield_app | 7 normalized tables with PK/FK/CHECK rules |
| 4 | `sql/olap/03_create_dw.sql` | root or greenfield_app | star schema: 1 fact + 4 dimensions |

Before running `00`, replace `change_me` with the team password (shared
privately, never committed) and put the same value in your `.env`:

```
DB_USER=greenfield_app
DB_PASSWORD=<team password>
```

Scripts 01–03 drop and recreate their tables, so re-running them wipes the
data in that schema.

**Database layers**

- **Staging** (`gf_staging`): `stg_employees`, `stg_employee_history`,
  `stg_projects`, `stg_project_assignments`, `stg_performance_reviews`. Same
  columns as the CSVs, no constraints, so the raw data lands unchanged.
- **OLTP** (`gf_oltp`): `departments`, `job_roles`, `employees`,
  `employee_role_history`, `projects`, `project_assignments`,
  `performance_reviews`. Primary and foreign keys on every table, plus CHECK
  rules for job level (1–5), rating (1–5) and allocation (1–100%). A role
  belongs to one department, so an employee's department comes from their role.
- **Data warehouse** (`gf_dw`): `fact_performance_reviews` (one row per
  review) with `dim_employee`, `dim_department`, `dim_project` and `dim_date`.
  Every dimension has its own surrogate key. `dim_employee` is SCD Type 2:
  `start_date`, `end_date` (9999-12-31 for the open row) and `is_current` (1/0).

### 5. Load the CSVs into staging

```powershell
python scripts/load_staging.py
```

Reads the 5 files in `data/processed/` and copies them into the `stg_*`
tables exactly as they are: duplicates, blanks and messy spellings included.
Each table is emptied first, so it is safe to run again. At the end it prints
the CSV row count next to the table row count for every table. The full
534k-row load takes about 25 seconds on a laptop.

```
table                         csv rows  table rows  check
stg_employees                  101,000     101,000  OK
stg_employee_history           132,452     132,452  OK
stg_projects                       500         500  OK
stg_project_assignments         90,350      90,350  OK
stg_performance_reviews        210,084     210,084  OK
```

Use `--only projects.csv` to reload a single file. If it says "Cannot connect",
check that MySQL is running and that `DB_USER` / `DB_PASSWORD` in `.env` are right.

### 6. Run the ETL (staging → OLTP → warehouse)

All transformations run as stored procedures inside MySQL. Install them once
(and again whenever a file in 04–10 changes):

```powershell
python scripts/run_sql.py --install
```

Then run the pipeline:

```powershell
python scripts/run_etl.py
```

It runs these steps and prints a summary for each:

1. `gf_oltp.sp_load_oltp_from_staging()`: cleans staging into the 7 OLTP
   tables (about 30 s). Full refresh, so ids start again from 1.
2. `gf_dw.sp_reset_warehouse()`: empties the warehouse, because the old rows
   point at the previous OLTP ids. The SCD2 history is rebuilt from
   `gf_oltp.employee_role_history`, so nothing is lost.
3. `gf_dw.sp_run_warehouse_etl()`: loads `dim_date`, `dim_department`,
   `dim_project`, `dim_employee` (SCD2) and `fact_performance_reviews`
   (in batches, one review year at a time). Only new or changed rows are
   written, so it can run any time.
4. `gf_dw.sp_validate_warehouse()`: 11 data quality checks, all must be 0.

Use `--skip-oltp` to refresh only the warehouse incrementally (steps 3–4),
or `--check-only` for just the checks. Everything can also be run in MySQL
Workbench: execute files 04–10 once, then the same `CALL`s in the order above.

| Script | Creates | SQL techniques |
|---|---|---|
| `sql/oltp/04_sp_load_oltp_from_staging.sql` | `sp_load_oltp_from_staging` | CTEs, `ROW_NUMBER` (dedupe, pick spelling), `LAG` (drop no-op history rows), `LEAD` (rebuild end dates), transaction + rollback handler |
| `sql/olap/05_sp_load_dim_date.sql` | `sp_load_dim_date(from, to)` | recursive CTE |
| `sql/olap/06_sp_load_dimensions.sql` | `sp_load_dim_department`, `sp_load_dim_project`, `sp_load_dim_employee(id)` | upserts, SCD Type 2 (expire + insert), `LEAD` |
| `sql/olap/07_sp_load_fact_reviews.sql` | `sp_load_fact_performance_reviews` | batch loop per review year, point-in-time join to the SCD2 version, `ROW_NUMBER` |
| `sql/olap/08_sp_run_warehouse_etl.sql` | `sp_run_warehouse_etl`, `sp_reset_warehouse` | calls the loaders in FK order |
| `sql/olap/09_sp_validate_warehouse.sql` | `sp_validate_warehouse` | `LEAD` gap/overlap check, reconciliation |
| `sql/olap/10_analytics_views.sql` | 7 reporting views | `LAG` (YoY), `DENSE_RANK`, `RANK`, `NTILE`, `ROW_NUMBER` |
| `sql/oltp/11_create_app_users.sql` | `app_users` (app logins) | `ENUM` role, `CHECK` with `REGEXP_LIKE`; never emptied by the OLTP reload |

**How SCD Type 2 works here.** Each row in `gf_oltp.employee_role_history`
is one job version. When an employee changes department, role, level or
income, their open history row is closed and a new one is opened.
`sp_load_dim_employee(id)` then closes the matching `dim_employee` row
(`end_date` = day before the change, `is_current` = 0) and inserts a new row
with a **new `employee_key`** (`is_current` = 1, `end_date` = 9999-12-31).
Facts keep pointing at the version that was valid on the review date, so
old reviews stay with the old department.

### 7. Use the Python application layer

The Streamlit app never writes SQL itself. It goes through three layers in
`src/greenfield/`:

| Layer | Class | What it does |
|---|---|---|
| `database/` | `DatabaseManager` | **Singleton** with one pool of **4** connections (`max_overflow=0`). `transaction()` commits on success and rolls back on any error. All values are bound as `:name` parameters (no SQL injection). MySQL errors become `DatabaseError` / `IntegrityViolation` / `DatabaseConnectionError`. |
| `models/` | `Employee`, `Project`, `PerformanceReview` | Dataclass entities with `validate()` / `check()` (the same rules as the CHECK constraints, with readable messages) and calculated fields: `full_name`, `is_active`, `tenure_years()`, `high_performer` (rating ≥ 4 and score ≥ 75), `duration_days`. |
| `managers/` | `EmployeeManager`, `ProjectManager`, `ReviewManager`, `AnalyticsManager`, `InsightsManager`, `UserManager` | CRUD on OLTP plus the warehouse refresh that keeps `gf_dw` in step, and analytics queries that return DataFrames. `UserManager` handles app accounts and sign-in. `InsightsManager` holds the dashboard queries (department scorecard, hiring cohorts, project health, workload, career moves) and the filterable review explorer (`ReviewFilter`). User-facing problems come out as `ValidationError`, `NotFoundError` or `BusinessRuleError`. |

```python
from greenfield.managers import EmployeeManager, AnalyticsManager

employees = EmployeeManager()                       # uses the shared DatabaseManager
person = employees.get(100001)
print(person.full_name, person.department_name, person.is_active)

# transfer to another department: new SCD2 version in dim_employee
employees.change_job(100001, effective_date="2026-06-01", job_role_id=8)
print(employees.warehouse_versions(100001))

AnalyticsManager().top_performers(department="Sales", top_n=5)
```

Business rules the managers enforce:

- **Job changes** (`change_job`) close the open history row and open a new one in
  one transaction, then refresh that employee's `dim_employee` rows. The reason
  (`department_transfer` / `promotion` / `salary_revision`) is worked out
  automatically. For a back-dated change, the facts from that date on are
  re-linked to the new version.
- **Profile edits** (`update_profile`) are Type 1: they overwrite name, email,
  etc. on every version.
- **Allocation** never goes over 100% for overlapping project assignments. The
  employee row is locked (`SELECT ... FOR UPDATE`) while checking.
- **Delete** is only for rows entered by mistake. Employees with reviews or
  assignments are deactivated instead (`deactivate` also ends their open
  assignments).
- **Review edits** rebuild that review's fact row.
- **App accounts** (`UserManager`): passwords are stored only as salted
  scrypt hashes; 5 wrong passwords lock the account for 15 minutes; there is
  always at least one active admin, and nobody can change their own role.
  The first admin is created from the command line:
  `python scripts/create_user.py --username admin --full-name "Your Name" --role admin`

Demo from the command line (read-only, or with `--scd2-demo`, which hires,
transfers and then removes a demo employee):

```powershell
python scripts/demo_managers.py --scd2-demo
```

### 8. Run the tests

```powershell
python -m pytest
```

Tests that use MySQL are skipped by default. The ETL tests empty the
staging, OLTP and warehouse tables, while the manager tests only add and remove
their own test rows. The insights and app-page tests only read, and the user tests add and remove their own `test.` accounts. To run them as well (then reload your data with
`load_staging.py` + `run_etl.py`):

```powershell
$env:GF_RUN_DB_TESTS = "1"; python -m pytest
```

### 9. Run the Streamlit app

```powershell
streamlit run app/streamlit_app.py
```

It opens at http://localhost:8501 and uses the same `.env` (or
`.streamlit/secrets.toml`) as the scripts. If MySQL cannot be reached the app
says so and stops. Pages only call the manager classes; no SQL lives in `app/`.

**Sign-in and roles.** Everyone signs in first. Create the first administrator
once with `python scripts/create_user.py --username admin --full-name "Your Name" --role admin`;
after that, admins add people on **Admin → Users & roles**.

| Role | Can use |
|---|---|
| Administrator | everything: dashboards, data entry including deletes, data quality & refresh, user accounts |
| HR | dashboards and data entry (add and update employees, projects, reviews), no deletes |
| Viewer | dashboards only (read-only) |

The menu only shows the pages a role may use, and every page checks the role
again, so typing a page address doesn't get around it. A role change or a
deactivated account applies on the person's next click. Someone whose password
was set by an admin must choose their own before anything else (**My account**).
Sessions end after 30 minutes without activity; reloading the browser tab
also signs you out.

**Dashboards** (read from the warehouse `gf_dw`, cached for 10 minutes; any save
in the app clears the cache)

| Page | What it shows |
|---|---|
| Executive overview | KPI tiles (headcount, attrition, rating and high-performer share vs last year, projects needing attention), rating and high-performer trends, attrition by department and income band, project health |
| Workforce insights | attrition risk per department (share or headcount) with the list of at-risk employees and CSV export; hiring cohorts: retention and hires per hiring year |
| Department analysis | scorecard for a chosen year with five ranks and an overall rank; any metric per department over the years |
| Projects & employees | workload (allocation bands per department, busiest projects), top performers, job changes per year from the SCD2 history, transfer flows, salary trends by department or role, and one employee's versions and review timeline |
| Review explorer | one row of filters (department, years, review cycle, job role, project, rating, high performers only), group by any of them, totals, chart, table and CSV of the matching reviews |

Every chart has a "Show data table" under it. Departments keep the same color on
every page, and red/amber/green is only used for risk and project health.

**Data entry** (writes to `gf_oltp` and refreshes `gf_dw` straight away)

| Page | What you can do |
|---|---|
| Employees | search and open an employee; edit details (SCD Type 1); record a transfer, promotion or pay rise (new SCD Type 2 version); record a leaver; see job history, warehouse versions, reviews and assignments; add a new hire |
| Projects | browse, create, edit or delete projects; see the team; assign people (allocation can't go over 100%) and end assignments |
| Reviews | add a review for an employee (project picked from their assignments), see the latest reviews, correct or delete one |
| Data quality & refresh | run the 11 warehouse checks, refresh the warehouse after changes made directly in MySQL, clear cached results (admins) |
| Users & roles | create accounts, change roles, deactivate people, reset passwords and unlock accounts (admins) |
| My account | see your role and change your password (everyone) |

Problems such as a missing field, an allocation over 100% or a duplicate email
are shown as messages on the page, not as errors.

### 10. Deploy to the cloud

The live app runs on **Streamlit Community Cloud** with the database on
**Aiven for MySQL**. One script builds the whole database on a new server
(schemas, tables, procedures, data, ETL, checks) and creates a limited login
for the app:

```powershell
python scripts/setup_database.py --check
python scripts/setup_database.py --app-user greenfield_app
```

The app reads its connection from Streamlit secrets (`DB_*` values and the CA
certificate as `DB_SSL_CA_PEM`); see `.streamlit/secrets.toml.example`.
Step-by-step instructions: [docs/deployment.md](docs/deployment.md).

## Git workflow

- `main` only receives code through Pull Requests. Nobody commits to it directly.
- One branch per feature, named by type:
  - `feature/<name>` – new functionality (e.g. `feature/data-synthesizer`)
  - `fix/<name>` – bug fixes
  - `chore/<name>` – setup, config, dependencies
  - `docs/<name>` – documentation only
- Commit messages start with the type: `feat:`, `fix:`, `chore:`, `docs:`, `test:`.
  Keep commits small and focused.
- Before opening a PR: pull the latest `main`, re-run the tests, and fill in what
  changed and how it was tested. At least one teammate reviews before merging.
- Delete the branch after it is merged.

```powershell
git checkout main
git pull
git checkout -b feature/<name>
# ...work and commit...
git push -u origin feature/<name>
```

## Roadmap

| # | Branch | Status |
|---|---|---|
| 0 | `chore/project-setup` | ✅ |
| 1 | `feature/data-synthesizer` | ✅ |
| 2 | `feature/database-design` | ✅ |
| 3 | `feature/staging-load` | ✅ |
| 4 | `feature/oltp-load`, `feature/warehouse-etl`, `feature/analytics-views`, `feature/etl-runner` | ✅ |
| 5 | `feature/db-manager` | ✅ |
| 6 | `feature/entities`, `feature/managers` | ✅ |
| 7 | `feature/insights-queries`, `feature/streamlit-data-entry` | ✅ |
| 8 | `feature/streamlit-dashboard` | ✅ |
| 9 | `feature/user-auth`, `feature/role-based-access` | ✅ |
| 10 | `feature/cloud-deployment` | ✅ |
| 11 | `docs/final-documentation` | planned |

## Dataset

[IBM HR Analytics Employee Attrition & Performance](https://www.kaggle.com/datasets/pavansubhasht/ibm-hr-analytics-attrition-dataset)
– 1,470 employees, 35 attributes. It is a single snapshot, so role and salary
history is generated synthetically (see `src/greenfield/synthesis`).
