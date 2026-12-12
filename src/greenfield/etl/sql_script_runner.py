"""Runs .sql files (including stored procedures) from Python."""

import re
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

from greenfield.config.settings import DatabaseSettings
from greenfield.utils.logger import get_logger

log = get_logger(__name__)

_DELIMITER_LINE = re.compile(r"^\s*DELIMITER\s+(\S+)\s*$", re.IGNORECASE)
_DESTRUCTIVE = re.compile(r"\b(DROP\s+TABLE|TRUNCATE\s+TABLE|DROP\s+DATABASE)\b", re.IGNORECASE)


def split_statements(sql_text: str) -> list[str]:
    """Split a script into single statements, the way MySQL Workbench does.

    Handles the DELIMITER command used around stored procedures: inside
    "DELIMITER $$ ... $$" the semicolons belong to the procedure body and
    must not end the statement. DELIMITER itself is a client command, so it
    is never sent to the server.
    """
    statements: list[str] = []
    buffer: list[str] = []
    delimiter = ";"

    for line in sql_text.splitlines():
        match = _DELIMITER_LINE.match(line)
        if match:
            delimiter = match.group(1)
            continue

        buffer.append(line)
        code = _strip_line_comment(line).rstrip()
        if code.endswith(delimiter):
            # drop the delimiter itself from the last line
            buffer[-1] = code[: -len(delimiter)]
            statement = "\n".join(buffer).strip()
            if _has_code(statement):
                statements.append(statement)
            buffer = []

    leftover = "\n".join(buffer).strip()
    if _has_code(leftover):
        statements.append(leftover)
    return statements


def _strip_line_comment(line: str) -> str:
    """Remove a trailing '-- comment', ignoring '--' inside quotes."""
    in_quote = None
    for i, ch in enumerate(line):
        if ch in ("'", '"') and in_quote in (None, ch):
            in_quote = None if in_quote else ch
        elif in_quote is None and line.startswith("--", i):
            return line[:i]
    return line


def _has_code(text: str) -> bool:
    return any(_strip_line_comment(line).strip() for line in text.splitlines())


class SqlScriptRunner:
    """Sends statements to MySQL one at a time and collects any result sets."""

    def __init__(self, settings: DatabaseSettings, engine: Engine | None = None):
        self._settings = settings
        self._engine = engine or create_engine(
            settings.url_for(settings.dw_schema),
            connect_args=settings.connect_args(),
            pool_pre_ping=True,
        )

    @property
    def settings(self) -> DatabaseSettings:
        return self._settings

    @staticmethod
    def is_destructive(sql_text: str) -> bool:
        """True if the script itself drops or empties tables (01-03 do, 04-11 don't).

        Only top-level statements count: the TRUNCATEs inside the body of
        sp_load_oltp_from_staging run when the procedure is CALLed, not when
        the script that creates it is run.
        """
        for statement in split_statements(sql_text):
            code = "\n".join(_strip_line_comment(line) for line in statement.splitlines()).strip()
            if _DESTRUCTIVE.match(code):
                return True
        return False

    def run_file(self, path: Path) -> list[pd.DataFrame]:
        path = Path(path)
        statements = split_statements(path.read_text(encoding="utf-8"))
        log.info("Running %s (%s statements)", path.name, len(statements))
        return self.run_statements(statements)

    def run_statements(self, statements: list[str]) -> list[pd.DataFrame]:
        results: list[pd.DataFrame] = []
        raw = self._engine.raw_connection()
        try:
            with raw.cursor() as cursor:
                for statement in statements:
                    cursor.execute(statement)
                    results.extend(self._collect_results(cursor))
                    raw.commit()
        except Exception:
            raw.rollback()
            raise
        finally:
            raw.close()
        return results

    def call(self, procedure: str, *args) -> list[pd.DataFrame]:
        """CALL a stored procedure and return every result set it SELECTs."""
        placeholders = ", ".join(["%s"] * len(args))
        raw = self._engine.raw_connection()
        try:
            with raw.cursor() as cursor:
                cursor.execute(f"CALL {procedure}({placeholders})", args)
                results = self._collect_results(cursor)
            raw.commit()
            return results
        except Exception:
            raw.rollback()
            raise
        finally:
            raw.close()

    @staticmethod
    def _collect_results(cursor) -> list[pd.DataFrame]:
        # a CALL can return several result sets, plus a final status-only one
        frames = []
        while True:
            if cursor.description:
                columns = [col[0] for col in cursor.description]
                frames.append(pd.DataFrame(cursor.fetchall(), columns=columns))
            if not cursor.nextset():
                break
        return frames
