"""DataCo SQL Assistant — Streamlit Chat App.

Run with:  streamlit run app/app.py
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pandas as pd
import streamlit as st

# Ensure project root is on sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

# Load env
from dotenv import load_dotenv
load_dotenv(PROJECT_ROOT / ".env")

from app.theme import CUSTOM_CSS, COLORS, format_number
from app.analyzer import analyze_results, AnalysisResult
from app.chart_renderer import render_chart
from src.db import execute_with_timeout, QueryTimeout, get_schema_whitelist
from src.pipeline.final_sql import run_final_sql
from src.pipeline.generate import generate_candidates
from src.pipeline.hard_filter import hard_filter
from src.pipeline.relabel_difficulty import classify, DifficultyParseError
from src.pipeline.select import select

# ---------------------------------------------------------------------------
# Page config
# ---------------------------------------------------------------------------

st.set_page_config(
    page_title="DataCo SQL Assistant",
    page_icon="🔍",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(CUSTOM_CSS, unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Session state — chat history
# ---------------------------------------------------------------------------

if "messages" not in st.session_state:
    st.session_state["messages"] = []


# ---------------------------------------------------------------------------
# Example questions
# ---------------------------------------------------------------------------

EXAMPLES = [
    "Tổng doanh thu năm 2017 là bao nhiêu?",
    "Top 5 sản phẩm có doanh thu cao nhất?",
    "Doanh thu theo từng thị trường?",
    "So sánh doanh thu Consumer vs Corporate?",
    "Tỷ lệ giao hàng trễ là bao nhiêu?",
    "Xu hướng doanh thu theo từng quý năm 2017?",
    "Shipping mode nào được dùng nhiều nhất?",
    "Lợi nhuận trung bình mỗi đơn hàng?",
]


# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------

with st.sidebar:
    st.markdown("### 📝 Ví dụ câu hỏi")
    st.markdown("<small style='color:#94a3b8'>Click để thử ngay</small>", unsafe_allow_html=True)

    for ex in EXAMPLES:
        if st.button(ex, key=f"ex_{ex[:20]}", use_container_width=True):
            st.session_state["pending_example"] = ex

    st.markdown("---")

    if st.button("🗑️ Xóa lịch sử chat", use_container_width=True):
        st.session_state["messages"] = []
        st.rerun()

    st.markdown("---")
    st.markdown("### ℹ️ About")
    st.markdown(
        """
        <div style='font-size:0.8rem; color:#94a3b8;'>
        <b>DataCo SQL Assistant</b><br>
        Demo phương pháp <b>P1</b> — Generated-and-Filtered
        Few-Shot Prompting cho Text-to-SQL.<br><br>
        📊 10 loại biểu đồ tự động<br>
        💡 Insight 3 tầng<br>
        🔒 Database read-only
        </div>
        """,
        unsafe_allow_html=True,
    )


# ---------------------------------------------------------------------------
# Header
# ---------------------------------------------------------------------------

st.markdown(
    """
    <div class="app-header">
        <h1>🔍 DataCo SQL Assistant</h1>
        <span class="badge">Powered by P1 Pipeline</span>
    </div>
    """,
    unsafe_allow_html=True,
)


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------

def _is_greeting(text: str) -> bool:
    words = set(text.lower().strip().split())
    greetings = {"hi", "hello", "hey", "xin", "chào", "help", "giúp", "alo", "halo"}
    return len(words) <= 3 and bool(words & greetings)


def run_p1_pipeline(question: str) -> tuple[str | None, str | None, float]:
    t0 = time.perf_counter()
    try:
        schema = get_schema_whitelist()
        gen_result = generate_candidates(question)
        candidates = gen_result.candidates
        passed, _ = hard_filter(candidates, target_question=question, schema=schema)
        for c in passed:
            try:
                c.difficulty_rule = classify(c.demo_sql)
            except DifficultyParseError:
                c.difficulty_rule = None
        sel = select(passed, mode="strict")
        if not sel.picks:
            return None, "Không tạo được ví dụ phù hợp. Thử câu hỏi khác?", time.perf_counter() - t0
        fs = run_final_sql(question, examples=sel.picks, method="P1")
        return fs.sql, None, time.perf_counter() - t0
    except Exception as e:
        return None, f"Pipeline error: {e}", time.perf_counter() - t0


def execute_sql(sql: str) -> tuple[pd.DataFrame | None, str | None]:
    try:
        cols, rows = execute_with_timeout(sql, timeout_sec=15.0)
        if not cols:
            return pd.DataFrame(), None
        return pd.DataFrame(rows, columns=cols), None
    except QueryTimeout:
        return None, "Truy vấn quá lâu (timeout). Thử câu hỏi đơn giản hơn?"
    except Exception as e:
        return None, f"Lỗi SQL: {e}"


# ---------------------------------------------------------------------------
# Render functions (inside chat)
# ---------------------------------------------------------------------------

def render_metrics(analysis: AnalysisResult):
    if not analysis.metrics:
        return
    cols = st.columns(min(len(analysis.metrics), 3))
    for i, metric in enumerate(analysis.metrics):
        with cols[i % len(cols)]:
            val = metric.get("value", "")
            label = metric.get("label", "")
            fmt = metric.get("format", "number")
            if fmt == "currency" and isinstance(val, (int, float)):
                display_val = f"${format_number(val)}"
            elif fmt == "percent" and isinstance(val, (int, float)):
                display_val = f"{val:.1f}%"
            elif isinstance(val, (int, float)):
                display_val = format_number(val)
            else:
                display_val = str(val)
            st.markdown(
                f'<div class="metric-card"><div class="metric-value">{display_val}</div>'
                f'<div class="metric-label">{label}</div></div>',
                unsafe_allow_html=True,
            )


def render_charts(analysis: AnalysisResult, df: pd.DataFrame):
    if not analysis.charts:
        return
    if len(analysis.charts) == 1:
        fig = render_chart(df, analysis.charts[0])
        if fig:
            st.plotly_chart(fig, use_container_width=True)
    elif len(analysis.charts) >= 2:
        c1, c2 = st.columns(2)
        with c1:
            fig1 = render_chart(df, analysis.charts[0])
            if fig1:
                st.plotly_chart(fig1, use_container_width=True)
        with c2:
            fig2 = render_chart(df, analysis.charts[1])
            if fig2:
                st.plotly_chart(fig2, use_container_width=True)


def render_insight(analysis: AnalysisResult):
    parts = []
    if analysis.observation:
        parts.append(f'<div class="insight-observation">📊 <b>Quan sát:</b> {analysis.observation}</div>')
    if analysis.insight:
        parts.append(f'<div class="insight-analysis">💡 <b>Phân tích:</b> {analysis.insight}</div>')
    if analysis.conclusion:
        parts.append(f'<div class="insight-conclusion">🎯 <b>Khuyến nghị:</b> {analysis.conclusion}</div>')
    if parts:
        st.markdown(f'<div class="insight-box">{"".join(parts)}</div>', unsafe_allow_html=True)


def render_table(df: pd.DataFrame):
    if df is None or df.empty:
        return
    show_n = min(20, len(df))
    st.dataframe(df.head(show_n), use_container_width=True, hide_index=True)
    if len(df) > 20:
        with st.expander(f"Xem tất cả {len(df)} dòng"):
            st.dataframe(df, use_container_width=True, hide_index=True)


# ---------------------------------------------------------------------------
# Display a single result message from history
# ---------------------------------------------------------------------------

def display_result(msg: dict):
    """Render a stored result message."""
    result = msg.get("result", {})
    msg_type = result.get("type")

    if msg_type == "greeting":
        st.markdown(
            '<div class="greeting-card"><h3>👋 Xin chào!</h3>'
            '<p>Hãy hỏi tôi bất kỳ câu hỏi nào về dữ liệu bán hàng DataCo.</p>'
            '<p style="color:#667eea;font-size:0.85rem;">👈 Thử các ví dụ bên trái.</p></div>',
            unsafe_allow_html=True,
        )

    elif msg_type == "error":
        st.markdown(f'<div class="error-box">⚠️ {result["error"]}</div>', unsafe_allow_html=True)
        if result.get("sql"):
            with st.expander("🔧 SQL đã sinh"):
                st.code(result["sql"], language="sql")

    elif msg_type == "success":
        analysis = result.get("analysis")
        df_data = result.get("df")
        sql = result.get("sql", "")
        latency = result.get("latency", 0)

        # Rebuild objects
        if analysis:
            ar = AnalysisResult(**{k: v for k, v in analysis.items() if k != "raw_json"})
        else:
            ar = AnalysisResult()

        if df_data is not None:
            df = pd.DataFrame(df_data)
        else:
            df = pd.DataFrame()

        render_metrics(ar)
        render_charts(ar, df)

        if not df.empty:
            st.markdown("##### 📋 Dữ liệu")
            render_table(df)
        elif df is not None:
            st.info("Truy vấn trả về 0 kết quả.")

        render_insight(ar)

        with st.expander("🔧 Chi tiết kỹ thuật"):
            c1, c2 = st.columns([2, 1])
            with c1:
                st.code(sql, language="sql")
            with c2:
                st.markdown(f"- ⏱️ `{latency:.1f}s`")
                st.markdown(f"- 📊 `{len(df)} rows`")
                st.markdown(f"- 🎯 `P1`")


# ---------------------------------------------------------------------------
# Render chat history
# ---------------------------------------------------------------------------

for msg in st.session_state["messages"]:
    role = msg["role"]
    if role == "user":
        with st.chat_message("user"):
            st.markdown(msg["content"])
    elif role == "assistant":
        with st.chat_message("assistant", avatar="🔍"):
            display_result(msg)


# ---------------------------------------------------------------------------
# Handle new input
# ---------------------------------------------------------------------------

# Check for pending example
pending = st.session_state.pop("pending_example", None)

# Chat input
user_input = st.chat_input("Hỏi bất kỳ câu hỏi nào về dữ liệu DataCo...")

if pending:
    user_input = pending

if user_input and user_input.strip():
    # Add user message
    st.session_state["messages"].append({"role": "user", "content": user_input})

    with st.chat_message("user"):
        st.markdown(user_input)

    with st.chat_message("assistant", avatar="🔍"):
        # Greeting?
        if _is_greeting(user_input):
            result = {"type": "greeting"}
            display_result({"result": result})
            st.session_state["messages"].append({"role": "assistant", "result": result})

        else:
            with st.status("🔍 Đang xử lý...", expanded=True) as status:
                status.update(label="⚙️ Đang sinh SQL query...", state="running")
                sql, error, latency = run_p1_pipeline(user_input)

                if error:
                    status.update(label="❌ Lỗi", state="error")
                    result = {"type": "error", "error": error, "sql": sql}
                    display_result({"result": result})
                    st.session_state["messages"].append({"role": "assistant", "result": result})

                else:
                    status.update(label="🗄️ Đang truy vấn database...", state="running")
                    df, exec_error = execute_sql(sql)

                    if exec_error:
                        status.update(label="❌ Lỗi SQL", state="error")
                        result = {"type": "error", "error": exec_error, "sql": sql}
                        display_result({"result": result})
                        st.session_state["messages"].append({"role": "assistant", "result": result})

                    else:
                        status.update(label="📊 Đang phân tích kết quả...", state="running")
                        analysis = analyze_results(user_input, sql, df)
                        status.update(label="✅ Hoàn tất!", state="complete")

                        # Store as serializable dict
                        result = {
                            "type": "success",
                            "sql": sql,
                            "latency": latency,
                            "df": df.to_dict(orient="records") if df is not None else None,
                            "analysis": {
                                "display_mode": analysis.display_mode,
                                "charts": analysis.charts,
                                "metrics": analysis.metrics,
                                "observation": analysis.observation,
                                "insight": analysis.insight,
                                "conclusion": analysis.conclusion,
                            },
                        }
                        display_result({"result": result})
                        st.session_state["messages"].append({"role": "assistant", "result": result})

elif not st.session_state["messages"]:
    # Empty state — welcome
    st.markdown(
        '<div class="greeting-card"><h3>👋 Chào mừng bạn!</h3>'
        '<p>Tôi là DataCo SQL Assistant — hỏi tôi bất kỳ câu hỏi nào về dữ liệu bán hàng.</p>'
        '<p style="color:#667eea;font-size:0.85rem;">👈 Thử các ví dụ bên trái hoặc gõ câu hỏi bên dưới.</p></div>',
        unsafe_allow_html=True,
    )
