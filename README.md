# Greenfield Employee Analytics & Data Warehouse System

An employee analytics and data warehouse project built with Python and MySQL.

## Current scope

Phase 1 — Architecture, Modeling, and Data Ingestion:
- Source IBM HR Analytics dataset acquisition
- Synthetic scaling to 100,000+ employee records
- Historical employee changes for SCD Type 2
- MySQL staging schema
- OLTP ER model and OLAP Star Schema design

## Project setup

1. Create and activate a virtual environment.
2. Install dependencies: `pip install -r requirements.txt`
3. Copy `.env.example` to `.env` and configure your local database credentials.
4. Keep source and generated datasets in the appropriate `data/` subdirectories.

## Development

Run tests with: `pytest`

Do not commit credentials, virtual environments, or large dataset files.
See the project brief for full requirements and later implementation phases.
