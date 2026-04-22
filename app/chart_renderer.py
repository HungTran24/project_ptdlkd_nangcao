"""Plotly chart renderer — builds charts from analyzer JSON config.

Supports 10 chart types with the unified DataCo theme.
All charts use CHART_SEQUENCE colors and the dataco Plotly template.
"""

from __future__ import annotations

from typing import Any

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from app.theme import CHART_SEQUENCE, COLORS

# Ensure dataco template is registered
import app.theme  # noqa: F401 — side effect: registers template


def render_chart(df: pd.DataFrame, config: dict[str, Any]) -> go.Figure | None:
    """Build a Plotly figure from a chart config dict.

    Returns None if the config is invalid or chart type is unsupported.
    """
    chart_type = config.get("type", "bar")
    x = config.get("x")
    y = config.get("y")
    title = config.get("title", "")
    color = config.get("color")
    sort = config.get("sort")

    if not x or not y:
        return None

    # Validate columns exist
    all_cols = set(df.columns)
    if x not in all_cols:
        return None
    y_cols = y if isinstance(y, list) else [y]
    if not all(c in all_cols for c in y_cols):
        return None

    # Sort if requested
    if sort and isinstance(y, str) and y in df.columns:
        ascending = sort == "asc"
        df = df.sort_values(y, ascending=ascending)

    try:
        fig = _RENDERERS.get(chart_type, _render_bar)(df, x, y, title, color)
        _apply_common_style(fig, title)
        return fig
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Individual chart renderers
# ---------------------------------------------------------------------------


def _render_bar(df: pd.DataFrame, x: str, y: Any, title: str, color: str | None) -> go.Figure:
    if isinstance(y, list):
        return _render_grouped_bar(df, x, y, title, color)
    fig = px.bar(df, x=x, y=y, color=color, color_discrete_sequence=CHART_SEQUENCE)
    return fig


def _render_horizontal_bar(df: pd.DataFrame, x: str, y: Any, title: str, color: str | None) -> go.Figure:
    y_col = y if isinstance(y, str) else y[0]
    fig = px.bar(df, x=y_col, y=x, orientation="h", color=color, color_discrete_sequence=CHART_SEQUENCE)
    return fig


def _render_line(df: pd.DataFrame, x: str, y: Any, title: str, color: str | None) -> go.Figure:
    if isinstance(y, list):
        fig = go.Figure()
        for i, col in enumerate(y):
            fig.add_trace(go.Scatter(
                x=df[x], y=df[col], mode="lines+markers", name=col,
                line=dict(color=CHART_SEQUENCE[i % len(CHART_SEQUENCE)], width=2.5),
                marker=dict(size=6),
            ))
        return fig
    fig = px.line(df, x=x, y=y, color=color, color_discrete_sequence=CHART_SEQUENCE, markers=True)
    return fig


def _render_area(df: pd.DataFrame, x: str, y: Any, title: str, color: str | None) -> go.Figure:
    y_col = y if isinstance(y, str) else y[0]
    fig = px.area(df, x=x, y=y_col, color=color, color_discrete_sequence=CHART_SEQUENCE)
    fig.update_traces(line=dict(width=2), fillcolor=f"rgba(102, 126, 234, 0.15)")
    return fig


def _render_pie(df: pd.DataFrame, x: str, y: Any, title: str, color: str | None) -> go.Figure:
    y_col = y if isinstance(y, str) else y[0]
    fig = px.pie(
        df, names=x, values=y_col, color_discrete_sequence=CHART_SEQUENCE,
        hole=0.35,  # donut style
    )
    fig.update_traces(
        textposition="inside", textinfo="percent+label",
        textfont_size=12,
    )
    return fig


def _render_grouped_bar(df: pd.DataFrame, x: str, y: Any, title: str, color: str | None) -> go.Figure:
    y_cols = y if isinstance(y, list) else [y]
    fig = go.Figure()
    for i, col in enumerate(y_cols):
        fig.add_trace(go.Bar(
            x=df[x], y=df[col], name=col,
            marker_color=CHART_SEQUENCE[i % len(CHART_SEQUENCE)],
        ))
    fig.update_layout(barmode="group")
    return fig


def _render_stacked_bar(df: pd.DataFrame, x: str, y: Any, title: str, color: str | None) -> go.Figure:
    y_cols = y if isinstance(y, list) else [y]
    fig = go.Figure()
    for i, col in enumerate(y_cols):
        fig.add_trace(go.Bar(
            x=df[x], y=df[col], name=col,
            marker_color=CHART_SEQUENCE[i % len(CHART_SEQUENCE)],
        ))
    fig.update_layout(barmode="stack")
    return fig


def _render_scatter(df: pd.DataFrame, x: str, y: Any, title: str, color: str | None) -> go.Figure:
    y_col = y if isinstance(y, str) else y[0]
    fig = px.scatter(
        df, x=x, y=y_col, color=color, color_discrete_sequence=CHART_SEQUENCE,
        opacity=0.7, size_max=10,
    )
    return fig


def _render_heatmap(df: pd.DataFrame, x: str, y: Any, title: str, color: str | None) -> go.Figure:
    y_col = y if isinstance(y, str) else y[0]
    # Pivot data for heatmap
    if color and color in df.columns:
        pivot = df.pivot_table(index=color, columns=x, values=y_col, aggfunc="sum", fill_value=0)
    else:
        pivot = df.set_index(x)[[y_col]]
    fig = go.Figure(data=go.Heatmap(
        z=pivot.values,
        x=list(pivot.columns),
        y=list(pivot.index),
        colorscale=[[0, COLORS["bg_dark"]], [0.5, COLORS["primary"]], [1, COLORS["accent"]]],
        hoverongaps=False,
    ))
    return fig


# Registry
_RENDERERS = {
    "bar": _render_bar,
    "horizontal_bar": _render_horizontal_bar,
    "line": _render_line,
    "area": _render_area,
    "pie": _render_pie,
    "grouped_bar": _render_grouped_bar,
    "stacked_bar": _render_stacked_bar,
    "scatter": _render_scatter,
    "heatmap": _render_heatmap,
}


def _apply_common_style(fig: go.Figure, title: str) -> None:
    """Apply common styling to all charts."""
    fig.update_layout(
        template="dataco",
        title_text=title,
        height=380,
        margin=dict(l=40, r=20, t=50, b=40),
    )
