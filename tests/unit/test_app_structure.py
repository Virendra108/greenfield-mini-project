"""Checks on the Streamlit app that need no database or browser."""

import ast
import re
from pathlib import Path


APP = Path(__file__).resolve().parents[2] / "app"


def navigation_pages() -> list[str]:
    source = (APP / "streamlit_app.py").read_text(encoding="utf-8")
    return re.findall(r'st\.Page\("([^"]+)"', source)


def test_every_page_in_the_menu_exists_and_compiles():
    pages = navigation_pages()
    assert pages, "no st.Page entries found"
    for page in pages:
        path = APP / page
        assert path.exists(), page
        ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def test_every_page_file_is_in_the_menu():
    listed = {Path(p).name for p in navigation_pages()}
    on_disk = {p.name for p in (APP / "pages").glob("*.py")}
    assert on_disk == listed


def test_compact_numbers():
    from ui.components import compact_number

    assert compact_number(1284) == "1,284"
    assert compact_number(83999) == "84.0K"
    assert compact_number(4_200_000) == "4.2M"
    assert compact_number(None) == "–"
