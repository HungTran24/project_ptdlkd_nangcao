"""DataCo App — Unified color palette, Plotly template, and CSS theme.

This module defines the visual identity used across the entire app:
charts, metric cards, tables, and UI components.
"""

from __future__ import annotations

import plotly.graph_objects as go
import plotly.io as pio

# ---------------------------------------------------------------------------
# Color Palette
# ---------------------------------------------------------------------------

COLORS = {
    "primary": "#667eea",
    "secondary": "#764ba2",
    "accent": "#f093fb",
    "success": "#4ade80",
    "warning": "#fbbf24",
    "danger": "#f87171",
    "info": "#38bdf8",
    "bg_dark": "#0f0f23",
    "bg_card": "#1a1a3e",
    "bg_surface": "#12122b",
    "text": "#e2e8f0",
    "text_muted": "#94a3b8",
    "border": "rgba(102, 126, 234, 0.25)",
    "border_hover": "rgba(102, 126, 234, 0.6)",
}

# Ordered color sequence for chart series (bar segments, pie slices, etc.)
CHART_SEQUENCE = [
    "#667eea",  # primary blue-purple
    "#764ba2",  # deep purple
    "#f093fb",  # pink accent
    "#4ade80",  # green
    "#fbbf24",  # amber
    "#f87171",  # red
    "#38bdf8",  # sky blue
    "#a78bfa",  # violet
    "#fb923c",  # orange
    "#2dd4bf",  # teal
]


# ---------------------------------------------------------------------------
# Plotly Template
# ---------------------------------------------------------------------------


def _build_dataco_template() -> go.layout.Template:
    """Create a custom Plotly template matching the DataCo dark theme."""
    return go.layout.Template(
        layout=go.Layout(
            font=dict(family="Inter, sans-serif", color=COLORS["text"], size=13),
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
            colorway=CHART_SEQUENCE,
            title=dict(
                font=dict(size=16, color=COLORS["text"]),
                x=0.0,
                xanchor="left",
            ),
            xaxis=dict(
                gridcolor="rgba(148, 163, 184, 0.1)",
                linecolor="rgba(148, 163, 184, 0.2)",
                tickfont=dict(size=11),
                title_font=dict(size=12),
            ),
            yaxis=dict(
                gridcolor="rgba(148, 163, 184, 0.1)",
                linecolor="rgba(148, 163, 184, 0.2)",
                tickfont=dict(size=11),
                title_font=dict(size=12),
            ),
            legend=dict(
                bgcolor="rgba(0,0,0,0)",
                font=dict(size=11, color=COLORS["text_muted"]),
            ),
            hoverlabel=dict(
                bgcolor=COLORS["bg_card"],
                font_size=12,
                font_family="Inter, sans-serif",
                bordercolor=COLORS["border"],
            ),
            margin=dict(l=40, r=20, t=50, b=40),
        )
    )


DATACO_TEMPLATE = _build_dataco_template()
pio.templates["dataco"] = DATACO_TEMPLATE
pio.templates.default = "dataco"


# ---------------------------------------------------------------------------
# CSS for Streamlit
# ---------------------------------------------------------------------------

CUSTOM_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&display=swap');

/* Global */
html, body, [class*="css"] {
    font-family: 'Inter', sans-serif !important;
}

/* Hide Streamlit defaults */
#MainMenu {visibility: hidden;}
footer {visibility: hidden;}
header {visibility: hidden;}

/* Main container */
.block-container {
    padding-top: 1rem !important;
    max-width: 1200px !important;
}

/* Header gradient */
.app-header {
    background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
    padding: 1.2rem 2rem;
    border-radius: 12px;
    margin-bottom: 1.5rem;
    display: flex;
    justify-content: space-between;
    align-items: center;
}
.app-header h1 {
    color: white;
    font-size: 1.5rem;
    font-weight: 700;
    margin: 0;
}
.app-header .badge {
    background: rgba(255,255,255,0.15);
    color: rgba(255,255,255,0.85);
    padding: 4px 12px;
    border-radius: 20px;
    font-size: 0.75rem;
    border: 1px solid rgba(255,255,255,0.2);
}

/* Cards */
.glass-card {
    background: rgba(26, 26, 62, 0.7);
    backdrop-filter: blur(10px);
    border: 1px solid rgba(102, 126, 234, 0.2);
    border-radius: 12px;
    padding: 1.2rem;
    margin-bottom: 1rem;
    transition: all 0.3s ease;
}
.glass-card:hover {
    border-color: rgba(102, 126, 234, 0.5);
    box-shadow: 0 0 20px rgba(102, 126, 234, 0.1);
}

/* Metric card */
.metric-card {
    background: rgba(26, 26, 62, 0.8);
    backdrop-filter: blur(10px);
    border: 1px solid rgba(102, 126, 234, 0.25);
    border-radius: 12px;
    padding: 1.5rem;
    text-align: center;
    transition: all 0.3s ease;
}
.metric-card:hover {
    border-color: rgba(102, 126, 234, 0.6);
    box-shadow: 0 0 30px rgba(102, 126, 234, 0.15);
}
.metric-value {
    font-size: 2.5rem;
    font-weight: 700;
    color: #667eea;
    line-height: 1.2;
}
.metric-label {
    font-size: 0.85rem;
    color: #94a3b8;
    margin-top: 0.3rem;
}

/* Insight box */
.insight-box {
    background: rgba(26, 26, 62, 0.6);
    border-left: 3px solid #667eea;
    border-radius: 0 12px 12px 0;
    padding: 1.2rem 1.5rem;
    margin: 1rem 0;
}
.insight-observation { color: #e2e8f0; margin-bottom: 0.5rem; }
.insight-analysis { color: #f093fb; font-weight: 500; margin-bottom: 0.5rem; }
.insight-conclusion { color: #4ade80; font-style: italic; }

/* Greeting card */
.greeting-card {
    background: rgba(26, 26, 62, 0.5);
    border: 1px dashed rgba(102, 126, 234, 0.3);
    border-radius: 12px;
    padding: 2rem;
    text-align: center;
}
.greeting-card h3 { color: #667eea; }
.greeting-card p { color: #94a3b8; }

/* Example buttons in sidebar */
.example-btn {
    width: 100%;
    background: rgba(26, 26, 62, 0.5);
    border: 1px solid rgba(102, 126, 234, 0.2);
    border-radius: 8px;
    padding: 0.6rem 0.8rem;
    color: #e2e8f0;
    font-size: 0.8rem;
    text-align: left;
    cursor: pointer;
    transition: all 0.2s ease;
    margin-bottom: 0.4rem;
}
.example-btn:hover {
    border-color: rgba(102, 126, 234, 0.6);
    background: rgba(102, 126, 234, 0.1);
}

/* Progress steps */
.progress-step {
    padding: 0.3rem 0;
    font-size: 0.9rem;
}
.progress-done { color: #4ade80; }
.progress-active { color: #667eea; font-weight: 500; }
.progress-pending { color: #475569; }

/* Error message */
.error-box {
    background: rgba(248, 113, 113, 0.1);
    border: 1px solid rgba(248, 113, 113, 0.3);
    border-radius: 12px;
    padding: 1.2rem;
    color: #fca5a5;
}

/* SQL code block */
.sql-block {
    background: rgba(15, 15, 35, 0.8);
    border: 1px solid rgba(102, 126, 234, 0.15);
    border-radius: 8px;
    padding: 1rem;
    font-family: 'Fira Code', 'Consolas', monospace;
    font-size: 0.85rem;
    color: #e2e8f0;
    overflow-x: auto;
}
/* Force sidebar always visible */
[data-testid="stSidebar"] {
    min-width: 280px !important;
    max-width: 280px !important;
    transform: none !important;
    visibility: visible !important;
    position: relative !important;
}
[data-testid="stSidebar"][aria-expanded="false"] {
    min-width: 280px !important;
    max-width: 280px !important;
    transform: none !important;
    margin-left: 0 !important;
}
[data-testid="collapsedControl"] {
    display: none !important;
}
</style>
"""


# ---------------------------------------------------------------------------
# Helper: format numbers nicely
# ---------------------------------------------------------------------------


def format_number(val: float | int, precision: int = 1) -> str:
    """Format a number for display in metric cards."""
    if abs(val) >= 1_000_000_000:
        return f"{val / 1_000_000_000:,.{precision}f}B"
    if abs(val) >= 1_000_000:
        return f"{val / 1_000_000:,.{precision}f}M"
    if abs(val) >= 1_000:
        return f"{val / 1_000:,.{precision}f}K"
    if isinstance(val, float):
        return f"{val:,.{precision}f}"
    return f"{val:,}"
