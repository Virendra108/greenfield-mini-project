"""Database connection settings, read from the .env file in the project root."""

import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote_plus

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[3]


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
        # real environment variables win over the .env file
        load_dotenv(env_file or PROJECT_ROOT / ".env", override=False)

        missing = [name for name in ("DB_USER", "DB_PASSWORD") if not os.getenv(name)]
        if missing:
            raise RuntimeError(
                f"Missing {', '.join(missing)}. Copy .env.example to .env and fill in your MySQL login."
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
            ssl_ca=os.getenv("DB_SSL_CA", ""),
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
