"""Tests for the SQL script splitter (no database needed)."""

from greenfield.config.settings import PROJECT_ROOT
from greenfield.etl import PROCEDURE_SCRIPTS, SqlScriptRunner, split_statements


def test_plain_statements_split_on_semicolon():
    sql = "USE gf_dw;\nSELECT 1;\n\nSELECT 2;"
    assert split_statements(sql) == ["USE gf_dw", "SELECT 1", "SELECT 2"]


def test_procedure_body_stays_in_one_piece():
    sql = """
DROP PROCEDURE IF EXISTS p;
DELIMITER $$
CREATE PROCEDURE p()
BEGIN
    SELECT 1;
    SELECT 2;
END$$
DELIMITER ;
SELECT 3;
"""
    statements = split_statements(sql)
    assert len(statements) == 3
    assert statements[1].startswith("CREATE PROCEDURE p()")
    assert "SELECT 2;" in statements[1]
    assert statements[1].endswith("END")
    assert statements[2] == "SELECT 3"


def test_comments_are_handled():
    sql = """-- header comment only
CREATE DATABASE x;   -- trailing comment after the semicolon
SELECT '--not a comment;' AS txt;
-- a comment at the end
"""
    statements = split_statements(sql)
    assert len(statements) == 2
    assert statements[0].endswith("CREATE DATABASE x")
    assert "'--not a comment;'" in statements[1]


def test_destructive_scripts_are_detected():
    assert SqlScriptRunner.is_destructive("DROP TABLE IF EXISTS x;")
    assert SqlScriptRunner.is_destructive("truncate table x;")
    assert not SqlScriptRunner.is_destructive("DROP PROCEDURE IF EXISTS p;")
    # a TRUNCATE inside a procedure body only runs when the procedure is called
    body = """
DELIMITER $$
CREATE PROCEDURE p()
BEGIN
    TRUNCATE TABLE x;
END$$
DELIMITER ;
"""
    assert not SqlScriptRunner.is_destructive(body)


def test_procedure_scripts_exist_and_are_safe_to_rerun():
    for script in PROCEDURE_SCRIPTS:
        path = PROJECT_ROOT / script
        assert path.exists(), script
        text = path.read_text(encoding="utf-8")
        # 04 truncates OLTP inside its procedure body on purpose; the script
        # itself only creates the procedure
        statements = split_statements(text)
        assert statements, script
        assert all(not s.upper().startswith(("DROP TABLE", "TRUNCATE")) for s in statements), script


def test_each_procedure_file_creates_what_it_promises():
    expected = {
        "04_sp_load_oltp_from_staging.sql": ["sp_load_oltp_from_staging"],
        "06_sp_load_dimensions.sql": ["sp_load_dim_department", "sp_load_dim_project", "sp_load_dim_employee"],
        "07_sp_load_fact_reviews.sql": ["sp_load_fact_performance_reviews"],
        "08_sp_run_warehouse_etl.sql": ["sp_reset_warehouse", "sp_run_warehouse_etl"],
    }
    for script in PROCEDURE_SCRIPTS:
        name = script.rsplit("/", 1)[-1]
        if name not in expected:
            continue
        creates = [s for s in split_statements((PROJECT_ROOT / script).read_text(encoding="utf-8"))
                   if s.upper().startswith("CREATE PROCEDURE")]
        assert [s.split()[2].split("(")[0] for s in creates] == expected[name]
