"""Plotly chart helpers so every dashboard looks the same.

Rules followed everywhere:
  * one y-axis per chart (two measures = two charts)
  * colors follow the thing they stand for: each department always has the
    same color, risk/health use status colors, a single series uses one color
  * thin marks: 2px lines, 8px markers with a light ring, bars with a
    rounded end and a small gap; hairline solid gridlines
  * labels only where they help (line ends, bar tips); hover shows the rest
  * every chart has a data table under it (ui.components.table_view)
"""

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

# categorical colors, always used in this order (checked for color blindness)
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
DEPARTMENT_COLORS = {
    "Human Resources": SERIES[0],
    "Research & Development": SERIES[1],
    "Sales": SERIES[2],
}

# status colors are only used when the color means good / bad
GOOD, WARNING, SERIOUS, CRITICAL, NEUTRAL = "#0aac23", "#fbb315", "#f18a59", "#dc3c3d", "#c2c2c2"
RISK_COLORS = {"Low": GOOD, "Medium": SERIOUS, "High": CRITICAL}
HEALTH_COLORS = {"Healthy": GOOD, "Watch": WARNING, "At risk": CRITICAL, "No reviews yet": NEUTRAL}

# ordered categories (e.g. allocation bands) use one hue from light to dark
ORDINAL_BLUES = ["#84b9f3", "#338ced", "#1b64be", "#0e3d7e"]

INK, INK_SOFT, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
SURFACE = "#F6F8F5"          # page background from .streamlit/config.toml
FONT = "system-ui, -apple-system, 'Segoe UI', sans-serif"


def department_color(name: str) -> str:
    return DEPARTMENT_COLORS.get(name, NEUTRAL)


def style(fig: go.Figure, height: int = 320, y_title: str | None = None, x_title: str | None = None,
          legend: bool = True) -> go.Figure:
    fig.update_layout(
        template="plotly_white", height=height,
        margin=dict(l=8, r=56, t=40 if legend else 16, b=8),
        font=dict(family=FONT, color=INK, size=13),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        showlegend=legend,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0, title=None, font=dict(color=INK_SOFT)),
        hoverlabel=dict(bgcolor="white", font=dict(family=FONT, color=INK)),
        barcornerradius=4,
    )
    fig.update_xaxes(title=x_title, showgrid=False, linecolor=AXIS, ticks="",
                     tickfont=dict(color=INK_SOFT), title_font=dict(color=INK_SOFT))
    fig.update_yaxes(title=y_title, gridcolor=GRID, gridwidth=1, zeroline=False, linecolor=AXIS,
                     tickfont=dict(color=INK_SOFT), title_font=dict(color=INK_SOFT))
    return fig


def show(fig: go.Figure) -> None:
    st.plotly_chart(fig, theme=None, config={"displayModeBar": False, "responsive": True})


def line_chart(frame: pd.DataFrame, x: str, y: str, series: str | None = None,
               colors: dict[str, str] | None = None, y_title: str | None = None,
               value_format: str = "{:,.2f}", hover_format: str = ",.2f", height: int = 320) -> go.Figure:
    """One line per value of `series` (or a single line), each labelled at its end."""
    fig = go.Figure()
    groups = frame.groupby(series, sort=True) if series else [(None, frame)]
    # end labels closer than 4% of the value range would overlap: only the first is drawn
    span = (frame[y].max() - frame[y].min()) or 1
    placed: list[float] = []
    for name, part in groups:
        part = part.sort_values(x)
        color = (colors or {}).get(name, SERIES[0]) if series else SERIES[0]
        fig.add_trace(go.Scatter(
            x=part[x].tolist(), y=part[y].tolist(), name=str(name) if name is not None else y_title or y,
            mode="lines+markers", line=dict(width=2, color=color, shape="linear"),
            marker=dict(size=8, color=color, line=dict(width=2, color=SURFACE)),
            hovertemplate=f"%{{y:{hover_format}}}<extra>{name if name is not None else ''}</extra>"))
        last = part.iloc[-1]
        if all(abs(last[y] - other) / span > 0.04 for other in placed):
            placed.append(last[y])
            fig.add_annotation(x=last[x], y=last[y], text=value_format.format(last[y]), showarrow=False,
                               xanchor="left", xshift=8, font=dict(color=INK, size=12))
    fig.update_layout(hovermode="x unified")
    fig.update_xaxes(type="category" if frame[x].dtype == object else "-")
    if pd.api.types.is_integer_dtype(frame[x]):
        fig.update_xaxes(dtick=1)
    return style(fig, height=height, y_title=y_title, legend=bool(series))


def bar_chart(frame: pd.DataFrame, category: str, value: str, horizontal: bool = True,
              value_format: str = "{:,.0f}", color: str = SERIES[0], colors: dict[str, str] | None = None,
              value_title: str | None = None, height: int | None = None) -> go.Figure:
    """Single-measure bars with the value at the tip. `colors` only for status meaning.

    With more than 12 bars the tip labels are left out (too small to read);
    the axis, the hover text and the table under the chart carry the values.
    """
    marker_colors = [colors.get(c, color) for c in frame[category]] if colors else color
    labels = [value_format.format(v) for v in frame[value]] if len(frame) <= 12 else None
    bar = go.Bar(
        # plain lists: numpy string arrays are not always drawn as categories
        x=(frame[value] if horizontal else frame[category]).tolist(),
        y=(frame[category] if horizontal else frame[value]).tolist(),
        orientation="h" if horizontal else "v",
        marker=dict(color=marker_colors, line=dict(width=0)),
        text=labels, textposition="outside", cliponaxis=False,
        textfont=dict(color=INK, size=12),
        hovertemplate="%{y}: %{x}<extra></extra>" if horizontal else "%{x}: %{y}<extra></extra>")
    fig = go.Figure(bar)
    rows = len(frame)
    fig.update_layout(bargap=0.45 if rows > 3 else 0.6)
    if horizontal:
        fig.update_yaxes(autorange="reversed", gridcolor="rgba(0,0,0,0)")
        fig.update_xaxes(showgrid=True, gridcolor=GRID)
    else:
        fig.update_xaxes(type="category")
    fig = style(fig, height=height or max(220, 46 * rows + 70), legend=False)
    if horizontal:
        fig.update_xaxes(title=value_title, showgrid=True, gridcolor=GRID)
        fig.update_yaxes(showgrid=False)
    else:
        fig.update_yaxes(title=value_title)
    return fig


def stacked_bar(frame: pd.DataFrame, category: str, stack: str, value: str, colors: dict[str, str],
                order: list[str], share: bool = False, value_title: str | None = None,
                height: int | None = None) -> go.Figure:
    """Horizontal stacked bars; `share=True` shows each bar as 100%."""
    data = frame.copy()
    if share:
        totals = data.groupby(category)[value].transform("sum")
        data[value] = (100 * data[value] / totals).round(1)
    fig = go.Figure()
    for part in order:
        rows = data[data[stack] == part]
        fig.add_trace(go.Bar(
            y=rows[category], x=rows[value], name=part, orientation="h",
            marker=dict(color=colors[part], line=dict(width=2, color=SURFACE)),
            hovertemplate=f"{part}: %{{x:,.1f}}{'%' if share else ''}<extra>%{{y}}</extra>"))
    categories = list(dict.fromkeys(data[category]))
    fig.update_layout(barmode="stack", bargap=0.45)
    fig.update_yaxes(categoryorder="array", categoryarray=categories[::-1], showgrid=False)
    fig = style(fig, height=height or max(220, 56 * len(categories) + 90))
    # Plotly lists stacked traces backwards by default; keep the legend in stack order
    fig.update_layout(legend=dict(traceorder="normal"))
    fig.update_xaxes(title=value_title or ("Share of employees (%)" if share else None),
                     showgrid=True, gridcolor=GRID, ticksuffix="%" if share else "")
    return fig


def grouped_bar(frame: pd.DataFrame, category: str, measures: dict[str, str], y_title: str | None = None,
                height: int = 320) -> go.Figure:
    """Vertical bars, one color per measure, side by side for each category."""
    fig = go.Figure()
    for index, (column, label) in enumerate(measures.items()):
        fig.add_trace(go.Bar(x=frame[category], y=frame[column], name=label,
                             marker=dict(color=SERIES[index], line=dict(width=0)),
                             hovertemplate=f"{label}: %{{y:,}}<extra>%{{x}}</extra>"))
    fig.update_layout(barmode="group", bargap=0.35, bargroupgap=0.12)
    fig.update_xaxes(type="category")
    return style(fig, height=height, y_title=y_title)


def small_multiples(frame: pd.DataFrame, x: str, y: str, facet: str, y_title: str | None = None,
                    columns: int = 3, hover_format: str = ",.0f") -> go.Figure:
    """One small line chart per value of `facet`, all in one color and on one shared scale."""
    from plotly.subplots import make_subplots

    names = sorted(frame[facet].unique())
    rows = -(-len(names) // columns)
    fig = make_subplots(rows=rows, cols=columns, subplot_titles=names, shared_yaxes=True,
                        horizontal_spacing=0.04, vertical_spacing=0.14)
    for i, name in enumerate(names):
        part = frame[frame[facet] == name].sort_values(x)
        fig.add_trace(go.Scatter(
            x=part[x], y=part[y], mode="lines+markers", name=name, showlegend=False,
            line=dict(width=2, color=SERIES[0]), marker=dict(size=7, color=SERIES[0],
                                                             line=dict(width=2, color=SURFACE)),
            hovertemplate=f"%{{x}}: %{{y:{hover_format}}}<extra>{name}</extra>"),
            row=i // columns + 1, col=i % columns + 1)
    fig.update_annotations(font=dict(size=12, color=INK_SOFT))
    fig = style(fig, height=190 * rows + 40, legend=False)
    fig.update_xaxes(dtick=1, tickfont=dict(size=11))
    # every panel on the same scale, otherwise a flat line and a steep one look alike
    fig.update_yaxes(title=None, matches="y", rangemode="tozero", tickformat="~s")
    if y_title:
        fig.update_layout(title=dict(text=y_title, font=dict(size=12, color=INK_SOFT), x=0, y=0.995))
    return fig
