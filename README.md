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
| Hosting | Streamlit Community Cloud + hosted MySQL |

## Project structure

```
├── .streamlit/            Streamlit theme (secrets.toml stays local)
├── app/                   Streamlit entry point, pages and UI helpers
├── data/                  raw IBM CSV (tracked) + generated files (ignored)
├── docs/                  ER diagram, dimensional model, data dictionary
├── scripts/               command-line entry points (generate, load, run SQL/ETL)
├── sql/
│   ├── staging/           staging schema DDL
│   ├── oltp/              OLTP DDL + staging → OLTP load
│   └── olap/              warehouse DDL, stored procedures, analytics queries
├── src/greenfield/
│   ├── config/            settings (.env / st.secrets)
│   ├── database/          DatabaseConnection singleton
│   ├── models/            Employee, Project, Review entities
│   ├── managers/          data access layer (CRUD + analytics)
│   ├── synthesis/         dataset scaling and SCD2 history generation
│   ├── ingestion/         loaders into the staging schema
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

### 4. Run the tests

```powershell
python -m pytest
```

Later steps (loading staging, running the ETL, starting the app) are added to
this README as each feature branch is merged.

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
| 2 | `feature/database-design` | planned |
| 3 | `feature/staging-load` | planned |
| 4 | `feature/etl-pipeline` | planned |
| 5 | `feature/db-manager` | planned |
| 6 | `feature/entities-and-managers` | planned |
| 7 | `feature/streamlit-data-entry` | planned |
| 8 | `feature/streamlit-dashboard` | planned |
| 9 | `feature/cloud-deployment` | planned |
| 10 | `docs/final-documentation` | planned |


## Dataset

[IBM HR Analytics Employee Attrition & Performance](https://www.kaggle.com/datasets/pavansubhasht/ibm-hr-analytics-attrition-dataset)
– 1,470 employees, 35 attributes. It is a single snapshot, so role and salary
history is generated synthetically (see `src/greenfield/synthesis`).
