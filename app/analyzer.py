"""Analyzer — LLM-based chart selection and 3-layer insight generator.

Takes a question + SQL + DataFrame, calls LLM to determine:
- How to display the results (metric, table, chart, greeting)
- Which chart(s) to use (max 2)
- 3-layer insight: Observation → Insight → Conclusion
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from src.utils.config import load_protocol, project_root


@dataclass
class AnalysisResult:
    display_mode: str = "table"
    charts: list[dict[str, Any]] = field(default_factory=list)
    metrics: list[dict[str, Any]] = field(default_factory=list)
    observation: str = ""
    insight: str = ""
    conclusion: str = ""
    raw_json: dict[str, Any] = field(default_factory=dict)
    error: str | None = None


# ---------------------------------------------------------------------------
# Prompt rendering
# ---------------------------------------------------------------------------

_PROMPT_PATH = Path(__file__).parent / "prompts" / "analyze_results.txt"


def _render_prompt(question: str, sql: str, df: pd.DataFrame) -> str:
    """Render the analyzer prompt with actual data."""
    template = _PROMPT_PATH.read_text(encoding="utf-8")

    n_rows = len(df)
    n_sample = min(5, n_rows)

    # Column info
    col_info_parts = []
    for col in df.columns:
        dtype = str(df[col].dtype)
        col_info_parts.append(f"  - `{col}` ({dtype})")
    columns_info = "\n".join(col_info_parts)

    # Sample data as markdown table
    if n_rows > 0:
        sample_df = df.head(n_sample)
        sample_data = sample_df.to_markdown(index=False)
    else:
        sample_data = "(empty — 0 rows)"

    prompt = template.replace("{{QUESTION}}", question)
    prompt = prompt.replace("{{SQL}}", sql)
    prompt = prompt.replace("{{N_ROWS}}", str(n_rows))
    prompt = prompt.replace("{{COLUMNS_INFO}}", columns_info)
    prompt = prompt.replace("{{N_SAMPLE}}", str(n_sample))
    prompt = prompt.replace("{{SAMPLE_DATA}}", sample_data)
    return prompt


# ---------------------------------------------------------------------------
# LLM call
# ---------------------------------------------------------------------------


def _call_llm(prompt: str) -> str:
    """Call LLM for analysis using the project's llm module."""
    from src.llm import chat_completion

    response = chat_completion(
        messages=[{"role": "user", "content": prompt}],
        temperature=0.3,
        max_tokens=1500,
    )
    return response.text or ""


def _extract_json(text: str) -> dict[str, Any]:
    """Extract JSON from LLM response (possibly wrapped in ```json blocks)."""
    # Try to find JSON block
    match = re.search(r"```(?:json)?\s*\n?(.*?)```", text, re.DOTALL)
    if match:
        raw = match.group(1).strip()
    else:
        raw = text.strip()

    return json.loads(raw)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def analyze_results(question: str, sql: str, df: pd.DataFrame) -> AnalysisResult:
    """Analyze SQL results and generate chart config + insights.

    Args:
        question: The user's natural language question.
        sql: The generated SQL query.
        df: The DataFrame from executing the SQL.

    Returns:
        AnalysisResult with display_mode, charts, metrics, and 3-layer insight.
    """
    # Quick check: is this a greeting / non-data question?
    greeting_keywords = {"hi", "hello", "xin chào", "chào", "hey", "help", "giúp"}
    words = set(question.lower().strip().split())
    if len(words) <= 2 and words & greeting_keywords:
        return AnalysisResult(
            display_mode="greeting",
            observation="",
            insight="",
            conclusion="",
        )

    try:
        prompt = _render_prompt(question, sql, df)
        raw_text = _call_llm(prompt)
        data = _extract_json(raw_text)

        return AnalysisResult(
            display_mode=data.get("display_mode", "table"),
            charts=data.get("charts", []),
            metrics=data.get("metrics", []),
            observation=data.get("observation", ""),
            insight=data.get("insight", ""),
            conclusion=data.get("conclusion", ""),
            raw_json=data,
        )
    except json.JSONDecodeError as e:
        # Fallback: show table only
        return AnalysisResult(
            display_mode="table",
            error=f"JSON parse error: {e}",
        )
    except Exception as e:
        return AnalysisResult(
            display_mode="table",
            error=f"Analysis error: {e}",
        )
