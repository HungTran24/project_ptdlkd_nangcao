"""STAGE 5: Final SQL generation.

Renders one of three prompt templates depending on the method:

- ``B0``    -> ``prompts/prompt_zeroshot_v1.txt`` (no examples).
- ``B1,P1`` -> ``prompts/prompt_final_sql_v1.txt`` with 3 examples.
- ``A1,A2`` -> same as P1 (just different upstream selection path).

Returns the parsed SQL string + raw LLM response.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from src.llm import LLMResponse, chat_completion
from src.pipeline.hard_filter import Candidate
from src.utils.config import load_protocol, load_text


@dataclass
class FinalSQLResult:
    sql: str
    raw_text: str
    raw_response: LLMResponse
    extract_warning: str | None = None


_FENCED_SQL_RE = re.compile(r"```(?:sql)?\s*([\s\S]*?)```", re.IGNORECASE)
_SELECT_HEAD_RE = re.compile(r"(?is)\b(WITH\s|SELECT\s)")


def _extract_sql(text: str) -> tuple[str, str | None]:
    """Pull the first SQL block out of the model response."""
    m = _FENCED_SQL_RE.search(text)
    if m:
        body = m.group(1).strip().rstrip(";").strip()
        if body:
            return body, None
    # Fallback: find first SELECT / WITH and take to end-of-text
    m2 = _SELECT_HEAD_RE.search(text)
    if m2:
        body = text[m2.start() :].strip().rstrip(";").strip()
        return body, "no_fenced_sql_block_used_head_scan"
    return text.strip().rstrip(";").strip(), "no_select_or_with_found"


def _render_examples(examples: list[Candidate]) -> str:
    """Turn picked candidates into a readable Q→SQL block for the prompt."""
    blocks = []
    for i, c in enumerate(examples, 1):
        diff = c.difficulty_rule or c.difficulty_llm or "?"
        blocks.append(
            f"## Example {i} ({diff})\n\n"
            f"Question:\n{c.demo_question.strip()}\n\n"
            f"SQL:\n```sql\n{c.demo_sql.strip().rstrip(';')};\n```"
        )
    return "\n\n".join(blocks)


def _render_prompt(
    question: str,
    examples: list[Candidate] | None,
    *,
    method: str,
    no_guardrails: bool = False,
) -> str:
    base_schema = load_text("prompts/base_schema_v1.md")
    guardrails = "" if no_guardrails else load_text("prompts/domain_guardrails_v1.md")
    if method == "B0":
        tmpl = load_text("prompts/prompt_zeroshot_v1.txt")
        return (
            tmpl.replace("{{BASE_SCHEMA}}", base_schema)
            .replace("{{DOMAIN_GUARDRAILS}}", guardrails)
            .replace("{{QUESTION}}", question.strip())
        )
    # B1, P1, A1, A2 use prompt_final_sql_v1
    tmpl = load_text("prompts/prompt_final_sql_v1.txt")
    exs = examples or []
    return (
        tmpl.replace("{{BASE_SCHEMA}}", base_schema)
        .replace("{{DOMAIN_GUARDRAILS}}", guardrails)
        .replace("{{N_EXAMPLES}}", str(len(exs)))
        .replace("{{EXAMPLES_BLOCK}}", _render_examples(exs))
        .replace("{{QUESTION}}", question.strip())
    )


def run_final_sql(
    question: str,
    examples: list[Candidate] | None,
    *,
    method: str,
    no_guardrails: bool = False,
) -> FinalSQLResult:
    """Call the LLM to produce the final SQL for the given question+method."""
    cfg = load_protocol()["sampling"]
    prompt = _render_prompt(question, examples, method=method, no_guardrails=no_guardrails)
    messages = [{"role": "user", "content": prompt}]

    resp = chat_completion(
        messages=messages,
        temperature=float(cfg["temperature_final"]),
        max_tokens=int(cfg["max_tokens_final"]),
        seed=int(cfg["seed"]),
        top_p=float(cfg.get("top_p", 1.0)),
    )
    sql, warn = _extract_sql(resp.text)
    return FinalSQLResult(sql=sql, raw_text=resp.text, raw_response=resp, extract_warning=warn)


__all__ = ["FinalSQLResult", "run_final_sql"]
