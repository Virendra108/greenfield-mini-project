"""Checks on the Streamlit app that need no database or browser."""

import ast
import re
from decimal import Decimal
from pathlib import Path

import pandas as pd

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


def test_decimal_columns_become_numbers():
    from ui.dashboard_data import numbers_as_floats

    frame = pd.DataFrame({"name": ["Sales", "HR"], "avg": [Decimal("3.21"), None], "n": [1, 2]})
    clean = numbers_as_floats(frame)
    assert clean["avg"].dtype.kind == "f" and clean["avg"][0] == 3.21
    assert clean["name"].dtype == object


def test_line_chart_labels_each_line_end_once():
    from ui import charts

    frame = pd.DataFrame({"year": [2024, 2025, 2024, 2025], "dept": ["Sales", "Sales", "Human Resources",
                                                                      "Human Resources"],
                          "rating": [3.0, 3.2, 3.1, 3.3]})
    fig = charts.line_chart(frame, "year", "rating", series="dept", colors=charts.DEPARTMENT_COLORS)
    assert len(fig.data) == 2
    assert len(fig.layout.annotations) == 2
    # colors follow the department, not the order of the lines
    colors = {trace.name: trace.line.color for trace in fig.data}
    assert colors == {"Sales": charts.DEPARTMENT_COLORS["Sales"],
                      "Human Resources": charts.DEPARTMENT_COLORS["Human Resources"]}


def test_single_series_bar_chart_uses_one_color_and_has_no_legend():
    from ui import charts

    frame = pd.DataFrame({"dept": ["A", "B", "C"], "pct": [20.7, 19.2, 13.6]})
    fig = charts.bar_chart(frame, "dept", "pct", value_format="{:.1f}%")
    assert fig.data[0].marker.color == charts.SERIES[0]
    assert list(fig.data[0].text) == ["20.7%", "19.2%", "13.6%"]
    assert fig.layout.showlegend is False


def test_stacked_share_adds_up_to_100():
    from ui import charts

    frame = pd.DataFrame({"dept": ["A", "A", "B", "B"], "level": ["High", "Low", "High", "Low"],
                          "n": [1, 3, 2, 2]})
    fig = charts.stacked_bar(frame, "dept", "level", "n", colors=charts.RISK_COLORS, order=["High", "Low"],
                             share=True)
    totals = pd.DataFrame({t.name: list(t.x) for t in fig.data}).sum(axis=1)
    assert list(totals) == [100.0, 100.0]


def test_compact_numbers():
    from ui.components import compact_number

    assert compact_number(1284) == "1,284"
    assert compact_number(83999) == "84.0K"
    assert compact_number(4_200_000) == "4.2M"
    assert compact_number(None) == "–"
