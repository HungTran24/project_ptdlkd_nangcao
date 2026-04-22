"""Core logic for extracting and formatting experiment data."""

import json
from pathlib import Path
from typing import Any

from src.utils.config import load_protocol, resolve_path, load_text
from src.utils.jsonl import read_jsonl
from src.db import execute_with_timeout, compare_result_sets
from src.eval.metrics import evaluate_predictions
from src.pipeline.hard_filter import Candidate
from src.pipeline.select import select
from src.eval.error_taxonomy import classify_all

MAIN_OUT_ROOT = resolve_path("artifacts/runs/main")
BENCH_PATH = resolve_path(load_protocol()["paths"]["benchmark_final"])


def get_latest_run_dir(method: str) -> Path | None:
    method_dir = MAIN_OUT_ROOT / method
    if not method_dir.exists():
        return None
    runs = sorted([p for p in method_dir.iterdir() if p.is_dir() and (p / "predictions.jsonl").exists()])
    return runs[-1] if runs else None


def load_predictions(method: str, run_id: str = "latest") -> dict[str, dict[str, Any]]:
    if run_id == "latest":
        run_dir = get_latest_run_dir(method)
    else:
        run_dir = MAIN_OUT_ROOT / method / run_id
    
    if not run_dir or not run_dir.exists():
        return {}
    
    preds_file = run_dir / "predictions.jsonl"
    if not preds_file.exists():
        return {}
    
    return {r["id"]: r for r in read_jsonl(preds_file)}


def compare_runs(base: str, target: str, base_run: str = "latest", target_run: str = "latest") -> dict[str, list[str]]:
    b_dir = get_latest_run_dir(base) if base_run == "latest" else MAIN_OUT_ROOT / base / base_run
    t_dir = get_latest_run_dir(target) if target_run == "latest" else MAIN_OUT_ROOT / target / target_run
    
    # We must use evaluate_predictions to get actual EX match against gold
    b_res = evaluate_predictions(BENCH_PATH, b_dir / "predictions.jsonl", method=base)
    t_res = evaluate_predictions(BENCH_PATH, t_dir / "predictions.jsonl", method=target)
    
    b_map = {p.id: p.correct for p in b_res.per_question}
    t_map = {p.id: p.correct for p in t_res.per_question}
    
    common_qids = sorted(set(b_map.keys()) & set(t_map.keys()))
    res = {
        "both_correct": [],
        "base_only": [],
        "target_only": [],
        "both_wrong": [],
    }
    
    for qid in common_qids:
        b_ok = b_map[qid]
        t_ok = t_map[qid]
        
        if b_ok and t_ok:
            res["both_correct"].append(qid)
        elif b_ok and not t_ok:
            res["base_only"].append(qid)
        elif not b_ok and t_ok:
            res["target_only"].append(qid)
        else:
            res["both_wrong"].append(qid)
            
    return res


def build_inspection_report(method: str, qid: str, run_id: str = "latest") -> str:
    """Builds a highly structured, LLM-readable Markdown report for a specific question/method."""
    if run_id == "latest":
        run_dir = get_latest_run_dir(method)
    else:
        run_dir = MAIN_OUT_ROOT / method / run_id
        
    if not run_dir or not run_dir.exists():
        return f"# Error\nRun directory for {method} ({run_id}) not found."
    
    # Load benchmark
    bench = {r["id"]: r for r in read_jsonl(BENCH_PATH)}
    if qid not in bench:
        return f"# Error\nQID {qid} not found in benchmark."
    qrec = bench[qid]
    
    # Load prediction
    preds = load_predictions(method, run_id)
    if qid not in preds:
        return f"# Error\nQID {qid} not found in {method} predictions."
    pred = preds[qid]
    
    # Taxonomy Classification
    from src.eval.metrics import EvaluationResult
    # Mock an EvaluationResult just for this question
    class MockRes:
        pass
    mock_p = MockRes()
    mock_p.id = qid
    mock_p.question = qrec.get("question")
    mock_p.difficulty = qrec.get("difficulty")
    mock_p.gold_sql = qrec.get("gold_sql")
    mock_p.gen_sql = pred.get("gen_sql", "")
    mock_p.exec_ok = pred.get("exec_ok", False)
    mock_p.gen_error = pred.get("gen_error")
    mock_p.exec_error = pred.get("exec_error")
    
    # Check correctness properly to feed into taxonomy
    try:
        pc, pr = execute_with_timeout(mock_p.gen_sql, timeout_sec=5)
        mock_p.exec_rows_count = len(pr)
        match = compare_result_sets(gc, gr, pc, pr, mock_p.gold_sql)
        mock_p.correct = match
    except Exception:
        mock_p.exec_rows_count = None
        mock_p.correct = False
        
    tax = classify_all([mock_p])[0]

    lines = []
    lines.append(f"# Analysis Report: QID `{qid}` (Method: `{method}`)")
    lines.append(f"**Run Dir:** `{run_dir.name}`")
    lines.append(f"**Error Taxonomy Class:** `{tax.error_class}`\n")
    
    # 1. Question Context
    lines.append("## 1. Question Context")
    lines.append(f"**Question:** {qrec.get('question')}")
    lines.append(f"**Difficulty:** {qrec.get('difficulty')}")
    lines.append("\n**Gold SQL:**")
    lines.append(f"```sql\n{qrec.get('gold_sql')}\n```")
    
    try:
        gc, gr = execute_with_timeout(qrec['gold_sql'], timeout_sec=5)
        lines.append(f"**Gold Results:** ({len(gr)} rows) | First 3 rows: {gr[:3] if gr else '[]'}")
    except Exception as e:
        lines.append(f"**Gold Results:** ❌ Error executing Gold SQL: {e}")
        gc, gr = [], []
        
    # 2. Prediction Status
    lines.append("\n## 2. Prediction Status")
    lines.append(f"**Execution OK:** {pred.get('exec_ok')}")
    lines.append(f"**Gen Error:** {pred.get('gen_error', 'None')} | **Exec Error:** {pred.get('exec_error', 'None')}")
    gen_sql = pred.get("gen_sql", "")
    lines.append("\n**Predicted SQL:**")
    lines.append(f"```sql\n{gen_sql}\n```")
    
    if gen_sql:
        try:
            pc, pr = execute_with_timeout(gen_sql, timeout_sec=5)
            lines.append(f"**Pred Results:** ({len(pr)} rows) | First 3 rows: {pr[:3] if pr else '[]'}")
            match = compare_result_sets(gc, gr, pc, pr, qrec['gold_sql'])
            lines.append(f"\n**EX Match vs Gold:** {'✅ CORRECT' if match else '❌ WRONG'}")
        except Exception as e:
            lines.append(f"**Pred Results:** ❌ Execution Error: {e}")
            lines.append(f"\n**EX Match vs Gold:** ❌ WRONG")

    # 3. Pipeline Metrics (if not B0/B1)
    if method not in ("B0", "B1"):
        lines.append("\n## 3. Pipeline Processing")
        lines.append(f"- **Candidates Gen:** {pred.get('candidates_count', '?')}")
        lines.append(f"- **Filter Passed:**  {pred.get('candidates_passed_count', '?')}")
        lines.append(f"- **Difficulty Agreement:** {pred.get('difficulty_agreement', '?')}")
        lines.append(f"- **Bucket Status:**  {pred.get('bucket_status', '?')}")
        lines.append(f"- **Fallback Used:**  {pred.get('fallback_used', '?')}")
        
        reasons = pred.get('filter_report_summary', [])
        if reasons:
            lines.append("\n### Hard Filter Results")
            for i, r in enumerate(reasons, 1):
                status = "✅ PASS" if r.get("passed") else "❌ FAIL"
                rsn = f" -> {r.get('reasons')}" if r.get("reasons") else ""
                lines.append(f"* C{i}: {status}{rsn} (SQL preview: `{r.get('sql_preview', '')[:60]}...`)")
                
        # 4. Filtered Candidates List
        cand_file = run_dir / "candidates" / f"{qid}.json"
        if cand_file.exists():
            lines.append("\n### Candidate Details")
            cands_raw = json.loads(cand_file.read_text(encoding="utf-8")).get("candidates", [])
            cand_objs = []
            for i, c in enumerate(cands_raw, 1):
                idx = c.get('meta', {}).get('gen_index', i-1)
                lines.append(f"#### Cand {idx+1}: {c.get('difficulty_llm', '?')} / {c.get('difficulty_rule', '?')}")
                lines.append(f"> Q: {c.get('demo_question')}")
                lines.append(f"> SQL: `{c.get('demo_sql')}`")
                
                # Reconstruct obj for select
                cand_objs.append(Candidate(
                    demo_question=c.get("demo_question", ""),
                    demo_sql=c.get("demo_sql", ""),
                    difficulty_llm=c.get("difficulty_llm"),
                    difficulty_rule=c.get("difficulty_rule"),
                    meta=c.get("meta", {})
                ))
            
            # Show which were selected
            lines.append("\n### 🎯 Selected for Final SQL")
            sel_mode = "relaxed" if method == "A2" else "strict"
            sel_res = select(cand_objs, mode=sel_mode)
            for p in sel_res.picks:
                idx = p.meta.get('gen_index', '?') if p.meta else '?'
                lines.append(f"- **Cand {int(idx)+1}** ({p.difficulty_rule}): `{p.demo_question[:80]}...`")
            
        else:
            lines.append("\n*No candidates cache found.*")
            
    # 5. Prompts (Optional, keeping it concise unless requested)
    # Avoid dumping base schemas to save space, but focus on prompt structure
    lines.append("\n## 4. Cross-Method Check (Latest Runs)")
    cx_lines = []
    for m in ("B0", "B1", "P1", "A1", "A2", "A3"):
        run_dir_m = get_latest_run_dir(m)
        if not run_dir_m:
            continue
            
        m_res = evaluate_predictions(BENCH_PATH, run_dir_m / "predictions.jsonl", method=m)
        m_map = {p.id: p.correct for p in m_res.per_question}
        
        if qid in m_map:
            ok = m_map[qid]
            cx_lines.append(f"- **{m}**: {'✅ CORRECT' if ok else '❌ WRONG'}")
    if cx_lines:
        lines.extend(cx_lines)

    return "\n".join(lines)
