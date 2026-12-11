"""DatabaseManager tests. An in-memory SQLite engine stands in for MySQL."""

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

from greenfield.config import DatabaseSettings
from greenfield.database import DatabaseError, DatabaseManager, IntegrityViolation

SETTINGS = DatabaseSettings(host="localhost", port=3306, user="tester", password="secret")


@pytest.fixture(autouse=True)
def fresh_singleton():
    DatabaseManager.reset()
    yield
    DatabaseManager.reset()


@pytest.fixture
def db():
    # StaticPool keeps one connection, so the in-memory database survives between calls
    engine = create_engine("sqlite://", poolclass=StaticPool)
    manager = DatabaseManager(SETTINGS, engine=engine)
    manager.execute("CREATE TABLE people (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE)")
    return manager


def test_only_one_instance_is_created():
    first = DatabaseManager(SETTINGS)
    second = DatabaseManager()
    assert first is second


def test_pool_is_limited_to_four_connections():
    # creating the engine doesn't connect yet, so no MySQL server is needed here
    pool = DatabaseManager(SETTINGS).engine.pool
    assert pool.size() == 4
    assert pool._max_overflow == 0


def test_password_is_not_in_the_settings_repr():
    assert "secret" not in repr(DatabaseManager(SETTINGS).settings)


def test_commit_on_success(db):
    with db.transaction() as conn:
        conn.execute(text("INSERT INTO people (name) VALUES (:n)"), {"n": "Asha"})
        conn.execute(text("INSERT INTO people (name) VALUES (:n)"), {"n": "Ravi"})
    assert db.fetch_value("SELECT COUNT(*) FROM people") == 2


def test_rollback_when_a_statement_fails(db):
    with pytest.raises(IntegrityViolation):
        with db.transaction() as conn:
            conn.execute(text("INSERT INTO people (name) VALUES ('Asha')"))
            conn.execute(text("INSERT INTO people (name) VALUES ('Asha')"))   # duplicate
    assert db.fetch_value("SELECT COUNT(*) FROM people") == 0


def test_rollback_when_our_own_code_fails(db):
    with pytest.raises(RuntimeError):
        with db.transaction() as conn:
            conn.execute(text("INSERT INTO people (name) VALUES ('Asha')"))
            raise RuntimeError("business rule broken")
    assert db.fetch_value("SELECT COUNT(*) FROM people") == 0


def test_parameters_are_not_executed_as_sql(db):
    sneaky = "x'); DROP TABLE people; --"
    db.execute("INSERT INTO people (name) VALUES (:n)", {"n": sneaky})
    assert db.fetch_one("SELECT name FROM people WHERE name = :n", {"n": sneaky}) == {"name": sneaky}


def test_fetch_helpers(db):
    db.execute("INSERT INTO people (name) VALUES ('Asha'), ('Ravi')")
    assert [r["name"] for r in db.fetch_all("SELECT name FROM people ORDER BY name")] == ["Asha", "Ravi"]
    assert db.fetch_one("SELECT name FROM people WHERE id = :id", {"id": 99}) is None
    frame = db.fetch_df("SELECT id, name FROM people ORDER BY id")
    assert list(frame.columns) == ["id", "name"] and len(frame) == 2
    assert db.execute("UPDATE people SET name = UPPER(name)") == 2


def test_sql_errors_come_out_as_database_error(db):
    with pytest.raises(DatabaseError):
        db.fetch_all("SELECT * FROM table_that_does_not_exist")


def test_mysql_error_codes_are_recognised():
    class FakeMySQLError(Exception):
        pass

    duplicate = DatabaseManager._translate_driver(FakeMySQLError(1062, "Duplicate entry"))
    missing_parent = DatabaseManager._translate_driver(FakeMySQLError(1452, "foreign key fails"))
    assert isinstance(duplicate, IntegrityViolation) and duplicate.is_duplicate
    assert missing_parent.is_foreign_key and not missing_parent.is_duplicate
    assert type(DatabaseManager._translate_driver(FakeMySQLError(2003, "Can't connect"))).__name__ \
        == "DatabaseConnectionError"
