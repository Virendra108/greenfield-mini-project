"""Database connection settings.

Where each DB_* value comes from, first match wins:
  1. a real environment variable
  2. Streamlit secrets (.streamlit/secrets.toml locally, or the Secrets box
     on Streamlit Community Cloud) - only when running inside Streamlit
  3. the .env file in the project root
"""

import hashlib
import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote_plus

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[3]


def _streamlit_secrets() -> dict[str, str]:
    """Top-level values of st.secrets, or {} outside Streamlit / without a secrets file."""
    if "streamlit" not in sys.modules:
        return {}
    import streamlit as st

    try:
        return {key: str(value) for key, value in st.secrets.items() if not hasattr(value, "items")}
    except FileNotFoundError:
        # no secrets.toml: fine, .env is used instead
        return {}


def _ca_file_from_text(pem: str) -> str:
    """Hosted MySQL (Aiven) gives a CA certificate file. On Streamlit Cloud there is
    no file to upload, so its text goes into the secrets and is written out here."""
    pem = pem.strip() + "\n"
    path = Path(tempfile.gettempdir()) / f"greenfield_ca_{hashlib.sha256(pem.encode()).hexdigest()[:12]}.pem"
    if not path.exists():
        path.write_text(pem, encoding="ascii")
    return str(path)


@dataclass(frozen=True)
class DatabaseSettings:
    """Everything needed to open a MySQL connection.

    One MySQL server holds three schemas, so the schema is chosen per
    connection with url_for() instead of being fixed here.
    """

    host: str
    port: int
    user: str
    password: str
    staging_schema: str = "gf_staging"
    oltp_schema: str = "gf_oltp"
    dw_schema: str = "gf_dw"
    use_ssl: bool = False
    ssl_ca: str = ""

    @classmethod
    def from_env(cls, env_file: Path | None = None) -> "DatabaseSettings":
        # environment variables win, then Streamlit secrets, then the .env file
        for key, value in _streamlit_secrets().items():
            os.environ.setdefault(key, value)
        load_dotenv(env_file or PROJECT_ROOT / ".env", override=False)

        ssl_ca = os.getenv("DB_SSL_CA", "")
        if not ssl_ca and os.getenv("DB_SSL_CA_PEM", "").strip():
            ssl_ca = _ca_file_from_text(os.environ["DB_SSL_CA_PEM"])

        missing = [name for name in ("DB_USER", "DB_PASSWORD") if not os.getenv(name)]
        if missing:
            raise RuntimeError(
                f"Missing {', '.join(missing)}. Copy .env.example to .env (or, for Streamlit, "
                ".streamlit/secrets.toml.example to secrets.toml) and fill in your MySQL login."
            )

        return cls(
            host=os.getenv("DB_HOST", "localhost"),
            port=int(os.getenv("DB_PORT", "3306")),
            user=os.environ["DB_USER"],
            password=os.environ["DB_PASSWORD"],
            staging_schema=os.getenv("DB_STAGING_SCHEMA", "gf_staging"),
            oltp_schema=os.getenv("DB_OLTP_SCHEMA", "gf_oltp"),
            dw_schema=os.getenv("DB_DW_SCHEMA", "gf_dw"),
            use_ssl=os.getenv("DB_SSL", "false").strip().lower() in ("1", "true", "yes"),
            ssl_ca=ssl_ca,
        )

    def url_for(self, schema: str) -> str:
        """SQLAlchemy URL for one schema, e.g. settings.url_for(settings.staging_schema)."""
        # passwords with @ or : would break the URL, so they are escaped
        return (
            f"mysql+pymysql://{quote_plus(self.user)}:{quote_plus(self.password)}"
            f"@{self.host}:{self.port}/{schema}?charset=utf8mb4"
        )

    def connect_args(self) -> dict:
        """Extra driver options, only used for hosted MySQL that needs SSL."""
        if not self.use_ssl:
            return {}
        if self.ssl_ca:
            return {"ssl": {"ca": self.ssl_ca}}
        # no CA file given: traffic is still encrypted, but the server
        # certificate is not verified. Set DB_SSL_CA for a proper check.
        return {"ssl": {"check_hostname": False}}

    def __repr__(self) -> str:
        # keep the password out of logs and error messages
        return f"DatabaseSettings(host={self.host!r}, port={self.port}, user={self.user!r})"
