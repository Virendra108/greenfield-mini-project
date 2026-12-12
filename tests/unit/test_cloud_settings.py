"""Settings for the cloud: Streamlit secrets and the CA certificate as text."""

from pathlib import Path

import pytest

import greenfield.config.settings as settings_module
from greenfield.config import DatabaseSettings

DB_VARS = ("DB_HOST", "DB_PORT", "DB_USER", "DB_PASSWORD", "DB_SSL", "DB_SSL_CA", "DB_SSL_CA_PEM")
PEM = "-----BEGIN CERTIFICATE-----\nMIIBfakecertificatetext\n-----END CERTIFICATE-----"


@pytest.fixture
def env_file(monkeypatch, tmp_path):
    for name in DB_VARS:
        monkeypatch.delenv(name, raising=False)
    path = tmp_path / ".env"
    path.write_text("DB_USER=from_dotenv\nDB_PASSWORD=dotenv_pw\nDB_HOST=dotenv-host\n")
    return path


def with_secrets(monkeypatch, values: dict) -> None:
    monkeypatch.setattr(settings_module, "_streamlit_secrets", lambda: values)


def test_streamlit_secrets_win_over_the_env_file(monkeypatch, env_file):
    with_secrets(monkeypatch, {"DB_USER": "from_secrets", "DB_PASSWORD": "secret_pw", "DB_SSL": "true"})
    settings = DatabaseSettings.from_env(env_file)
    assert (settings.user, settings.password, settings.use_ssl) == ("from_secrets", "secret_pw", True)
    assert settings.host == "dotenv-host"          # not in the secrets, so .env still fills it


def test_real_environment_variables_win_over_secrets(monkeypatch, env_file):
    monkeypatch.setenv("DB_USER", "from_environment")
    with_secrets(monkeypatch, {"DB_USER": "from_secrets"})
    assert DatabaseSettings.from_env(env_file).user == "from_environment"


def test_ca_certificate_text_becomes_a_file_the_driver_can_use(monkeypatch, env_file):
    with_secrets(monkeypatch, {"DB_SSL": "true", "DB_SSL_CA_PEM": PEM})
    settings = DatabaseSettings.from_env(env_file)
    path = Path(settings.ssl_ca)
    assert path.exists() and path.read_text().strip() == PEM
    assert settings.connect_args() == {"ssl": {"ca": str(path)}}
    # same text, same file: no new file on every page load
    assert DatabaseSettings.from_env(env_file).ssl_ca == settings.ssl_ca


def test_a_ca_file_path_wins_over_the_text(monkeypatch, env_file, tmp_path):
    ca_file = tmp_path / "ca.pem"
    ca_file.write_text(PEM)
    with_secrets(monkeypatch, {"DB_SSL": "true", "DB_SSL_CA": str(ca_file), "DB_SSL_CA_PEM": PEM})
    assert DatabaseSettings.from_env(env_file).ssl_ca == str(ca_file)


def test_no_secrets_outside_streamlit(monkeypatch):
    monkeypatch.delitem(__import__("sys").modules, "streamlit", raising=False)
    assert settings_module._streamlit_secrets() == {}
