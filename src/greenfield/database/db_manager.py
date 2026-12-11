"""One shared MySQL connection pool for the whole application.

Every manager class (and later the Streamlit pages) talks to MySQL through
DatabaseManager. It is a singleton: the first call creates the engine and its
pool of 4 connections, every later call gets the same object back. Without
this each Streamlit rerun would open new connections until MySQL refuses.

Usage:
    db = DatabaseManager()                       # settings come from .env
    rows = db.fetch_all("SELECT * FROM employees WHERE employee_id = :id", {"id": 7})

    with db.transaction() as conn:               # commit on success, rollback on error
        conn.execute(text("UPDATE ..."), {...})
        conn.execute(text("INSERT ..."), {...})

Values are always passed as parameters (":name" placeholders), never pasted
into the SQL string, so user input can't change the query (SQL injection).
"""

import threading
from contextlib import contextmanager
from typing import Any, Iterator, Mapping

import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError, SQLAlchemyError

from greenfield.config.settings import DatabaseSettings
from greenfield.utils.logger import get_logger

log = get_logger(__name__)

Params = Mapping[str, Any] | None


class DatabaseError(Exception):
    """Something went wrong talking to MySQL. The original error is in __cause__."""


class DatabaseConnectionError(DatabaseError):
    """MySQL can't be reached (server down, wrong host/port/password)."""


class IntegrityViolation(DatabaseError):
    """A constraint said no: duplicate key, missing foreign key, failed CHECK."""

    def __init__(self, message: str, mysql_code: int | None = None):
        super().__init__(message)
        self.mysql_code = mysql_code

    @property
    def is_duplicate(self) -> bool:
        return self.mysql_code == 1062

    @property
    def is_foreign_key(self) -> bool:
        # 1451: row is still referenced, 1452: referenced row doesn't exist
        return self.mysql_code in (1451, 1452)

    @property
    def is_check_failure(self) -> bool:
        return self.mysql_code == 3819


class DatabaseManager:
    """Singleton wrapper around a SQLAlchemy engine with a fixed pool of 4."""

    POOL_SIZE = 4

    _instance: "DatabaseManager | None" = None
    _lock = threading.Lock()

    def __new__(cls, settings: DatabaseSettings | None = None, engine: Engine | None = None):
        # double-checked locking: Streamlit runs pages in threads, so two
        # sessions starting at the same moment must not build two pools
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    instance = super().__new__(cls)
                    instance._setup(settings, engine)
                    cls._instance = instance
        return cls._instance

    def _setup(self, settings: DatabaseSettings | None, engine: Engine | None) -> None:
        self._settings = settings or DatabaseSettings.from_env()
        self._engine = engine or create_engine(
            self._settings.url_for(self._settings.oltp_schema),
            connect_args=self._settings.connect_args(),
            pool_size=self.POOL_SIZE,
            max_overflow=0,        # never more than 4 connections at once
            pool_timeout=30,       # wait up to 30 s for a free connection
            pool_recycle=1800,     # MySQL closes idle connections after a while
            pool_pre_ping=True,    # test a connection before handing it out
        )
        log.info("Database pool ready for %s (size %s)", self._settings, self.POOL_SIZE)

    @classmethod
    def reset(cls) -> None:
        """Close the pool and forget the instance (used by tests)."""
        with cls._lock:
            if cls._instance is not None:
                cls._instance._engine.dispose()
            cls._instance = None

    # -- properties -------------------------------------------------------

    @property
    def engine(self) -> Engine:
        return self._engine

    @property
    def settings(self) -> DatabaseSettings:
        return self._settings

    @property
    def oltp(self) -> str:
        """Schema name of the OLTP database, for queries that name it."""
        return self._settings.oltp_schema

    @property
    def dw(self) -> str:
        """Schema name of the warehouse."""
        return self._settings.dw_schema

    # -- transactions -----------------------------------------------------

    @contextmanager
    def transaction(self) -> Iterator[Connection]:
        """Run several statements as one unit: all are saved or none are."""
        try:
            conn = self._engine.connect()
        except SQLAlchemyError as err:
            raise self._translate(err) from err

        trans = conn.begin()
        try:
            yield conn
            trans.commit()
        except SQLAlchemyError as err:
            trans.rollback()
            raise self._translate(err) from err
        except Exception:
            # errors raised by our own code (e.g. a business rule) also undo the work
            trans.rollback()
            raise
        finally:
            conn.close()

    # -- simple helpers (each runs in its own transaction) ----------------

    def fetch_all(self, sql: str, params: Params = None) -> list[dict]:
        with self.transaction() as conn:
            return [dict(row) for row in conn.execute(text(sql), params or {}).mappings()]

    def fetch_one(self, sql: str, params: Params = None) -> dict | None:
        rows = self.fetch_all(sql, params)
        return rows[0] if rows else None

    def fetch_value(self, sql: str, params: Params = None) -> Any:
        with self.transaction() as conn:
            return conn.execute(text(sql), params or {}).scalar()

    def fetch_df(self, sql: str, params: Params = None) -> pd.DataFrame:
        with self.transaction() as conn:
            result = conn.execute(text(sql), params or {})
            return pd.DataFrame(result.fetchall(), columns=list(result.keys()))

    def execute(self, sql: str, params: Params = None) -> int:
        """Run an INSERT/UPDATE/DELETE and return the number of rows it touched."""
        with self.transaction() as conn:
            return conn.execute(text(sql), params or {}).rowcount

    def call_procedure(self, name: str, args: tuple = ()) -> list[pd.DataFrame]:
        """CALL a stored procedure and return every result set it SELECTs.

        Goes through the raw PyMySQL cursor because SQLAlchemy only exposes
        the first result set of a CALL.
        """
        placeholders = ", ".join(["%s"] * len(args))
        try:
            raw = self._engine.raw_connection()
        except SQLAlchemyError as err:
            raise self._translate(err) from err
        try:
            with raw.cursor() as cursor:
                cursor.execute(f"CALL {name}({placeholders})", args)
                frames = []
                while True:
                    if cursor.description:
                        columns = [col[0] for col in cursor.description]
                        frames.append(pd.DataFrame(cursor.fetchall(), columns=columns))
                    if not cursor.nextset():
                        break
            raw.commit()
            return frames
        except Exception as err:
            raw.rollback()
            if isinstance(err, SQLAlchemyError):
                raise self._translate(err) from err
            # PyMySQL errors come through unwrapped on a raw connection
            if err.__class__.__module__.startswith("pymysql"):
                raise self._translate_driver(err) from err
            raise
        finally:
            raw.close()

    def ping(self) -> bool:
        """True if MySQL answers, used by the app's status indicator."""
        try:
            return self.fetch_value("SELECT 1") == 1
        except DatabaseError:
            return False

    # -- error translation ------------------------------------------------

    @classmethod
    def _translate(cls, err: SQLAlchemyError) -> DatabaseError:
        if isinstance(err, DBAPIError) and err.orig is not None:
            return cls._translate_driver(err.orig, fallback=err)
        return DatabaseError(str(err))

    @staticmethod
    def _translate_driver(orig: Exception, fallback: Exception | None = None) -> DatabaseError:
        code = orig.args[0] if orig.args and isinstance(orig.args[0], int) else None
        message = orig.args[1] if len(orig.args) > 1 else str(fallback or orig)
        if code in (1062, 1451, 1452, 3819, 1048) or isinstance(fallback, IntegrityError):
            return IntegrityViolation(message, code)
        # 2003: can't connect, 1045: access denied, 2013: lost connection
        if code in (2003, 1045, 2013, 2006) or (isinstance(fallback, OperationalError) and code is None):
            return DatabaseConnectionError(message)
        return DatabaseError(message)
