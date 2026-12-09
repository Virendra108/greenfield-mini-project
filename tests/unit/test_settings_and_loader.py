"""Tests for DB settings and the staging loader that don't need a database."""

import pytest

from greenfield.config import DatabaseSettings
from greenfield.ingestion import StagingLoader, StagingLoadError

DB_VARS = ("DB_HOST", "DB_PORT", "DB_USER", "DB_PASSWORD", "DB_STAGING_SCHEMA",
           "DB_OLTP_SCHEMA", "DB_DW_SCHEMA", "DB_SSL", "DB_SSL_CA")


@pytest.fixture
def clean_env(monkeypatch, tmp_path):
    """Start each test with no DB_* variables and an empty .env file."""
    for name in DB_VARS:
        monkeypatch.delenv(name, raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("")
    return env_file


def make_settings(**overrides):
    values = dict(host="localhost", port=3306, user="app", password="secret")
    values.update(overrides)
    return DatabaseSettings(**values)


def test_settings_read_from_env_file(clean_env):
    clean_env.write_text("DB_USER=app\nDB_PASSWORD=pw\nDB_PORT=3307\n")
    settings = DatabaseSettings.from_env(clean_env)
    assert settings.user == "app"
    assert settings.port == 3307
    assert settings.staging_schema == "gf_staging"
    assert settings.use_ssl is False


def test_missing_credentials_give_clear_error(clean_env):
    with pytest.raises(RuntimeError, match="DB_USER"):
        DatabaseSettings.from_env(clean_env)


def test_url_escapes_special_characters():
    url = make_settings(password="p@ss:word/1").url_for("gf_staging")
    assert "p%40ss%3Aword%2F1" in url
    assert url.endswith("/gf_staging?charset=utf8mb4")


def test_password_not_shown_in_repr():
    assert "secret" not in repr(make_settings())


def test_ssl_options():
    assert make_settings().connect_args() == {}
    assert make_settings(use_ssl=True, ssl_ca="ca.pem").connect_args() == {"ssl": {"ca": "ca.pem"}}


def test_loader_rejects_unknown_file(tmp_path):
    loader = StagingLoader(make_settings(), csv_dir=tmp_path)
    with pytest.raises(StagingLoadError, match="Unknown file"):
        loader.load_file("salaries.csv")


def test_loader_reports_missing_csv(tmp_path):
    loader = StagingLoader(make_settings(), csv_dir=tmp_path)
    with pytest.raises(StagingLoadError, match="generate_dataset"):
        loader.load_file("projects.csv")


def test_every_generated_file_has_a_table():
    expected = {"employees.csv", "employee_history.csv", "projects.csv",
                "project_assignments.csv", "performance_reviews.csv"}
    assert set(StagingLoader.FILE_TABLE_MAP) == expected
