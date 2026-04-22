# Generated-and-Filtered Few-Shot Text-to-SQL

Nghiên cứu Text-to-SQL trên cơ sở dữ liệu bán lẻ DataCo sử dụng phương pháp **Generated-and-Filtered Few-Shot Prompting** với LLM `openai/gpt-oss-120b` qua Groq API.

## Tổng quan phương pháp

So sánh 5 phương pháp trên benchmark 100 câu hỏi (`benchmark_final_v1.jsonl`):

| Method | Mô tả | LLM calls/câu |
|--------|-------|----------------|
| **B0** | Zero-shot: schema + guardrails + question | 1 |
| **B1** | Fixed few-shot 1-1-1 (3 demo cố định) | 1 |
| **P1** | Generated + Filtered + Selected 1-1-1 (**proposed**) | 2 |
| **A1** | Ablation: bỏ hard filter (chỉ parser fail-safe) | 2 |
| **A2** | Ablation: bỏ constraint 1-1-1 (relaxed selection) | 2 |

### Pipeline P1 (5 stages)

```
Target Question → [Generate 6 candidates] → [Hard filter] → [Relabel difficulty]
                → [Select 1-1-1] → [Final SQL generation]
```

## Cấu trúc thư mục

```
project/
├── configs/
│   ├── protocol_v1.yaml              # Cấu hình toàn bộ pipeline
│   └── difficulty_rubric_v1.md        # Tiêu chí phân loại EASY/NON_NESTED/NESTED
│
├── prompts/
│   ├── base_schema_v1.md              # Schema description cho LLM
│   ├── domain_guardrails_v1.md        # Domain rules & forbidden patterns
│   ├── prompt_zeroshot_v1.txt         # Template B0
│   ├── prompt_final_sql_v1.txt        # Template B1/P1/A1/A2
│   └── prompt_generate_examples_v1.txt # Template sinh candidates (P1)
│
├── src/
│   ├── db.py                          # SQLite executor & result comparison
│   ├── llm.py                         # LLM wrapper (Groq API, rate limit, budget)
│   ├── pipeline/
│   │   ├── generate.py                # Stage 1: sinh 6 demo candidates
│   │   ├── hard_filter.py             # Stage 2: lọc SQL validity
│   │   ├── relabel_difficulty.py      # Stage 3: gán difficulty bằng rule-based
│   │   ├── select.py                  # Stage 4: chọn 1-1-1 (EASY/NON_NESTED/NESTED)
│   │   ├── final_sql.py               # Stage 5: sinh SQL cuối cùng
│   │   └── runner.py                  # Orchestrator chạy end-to-end
│   ├── eval/
│   │   └── metrics.py                 # Execution Accuracy (EX) evaluation
│   └── utils/                         # jsonl, logging, seeding, config
│
├── notebooks/
│   ├── 01_benchmark_cleanup.ipynb     # Làm sạch benchmark → benchmark_final_v1.jsonl
│   ├── 02_prompt_pipeline_dev.ipynb   # Phát triển & validate pipeline trên dev set
│   └── 03_main_experiments.ipynb      # Chạy thí nghiệm chính B0/B1/P1/A1/A2
│
├── data/
│   ├── dataco_final.sqlite            # Database SQLite (~127MB, không track git)
│   ├── dev_set_v1.jsonl               # Dev set 10 câu
│   ├── benchmark_raw/                 # Benchmark thô (100 câu)
│   └── benchmark_final/               # Benchmark đã clean + fixed demos
│
├── app/                               # Streamlit demo app
│   ├── app.py                         # Main app
│   ├── analyzer.py                    # LLM-powered analysis
│   ├── chart_renderer.py              # Tự động sinh biểu đồ
│   └── theme.py                       # UI theme
│
├── tests/                             # Unit tests
├── artifacts/                         # Output (runs, tables, figures, reports)
├── requirements.txt
└── .env.example
```

## Yêu cầu

- Python 3.10+
- Groq API key (free Developer tier đủ dùng)
- ~127MB disk cho SQLite database

## Cài đặt

```bash
# 1. Tạo virtual environment
python -m venv .venv

# Windows PowerShell:
.venv\Scripts\Activate.ps1
# Linux/macOS:
source .venv/bin/activate

# 2. Cài dependencies
pip install -r requirements.txt

# 3. Cấu hình API key
cp .env.example .env
# Mở .env và điền GROQ_API_KEY=gsk_...

# 4. Đảm bảo database tồn tại
# File: data/dataco_final.sqlite (~127MB)
# Nếu chưa có, tải từ link trong báo cáo.
```

## Chạy thí nghiệm

### Cách 1: Dùng Notebooks (khuyến nghị)

Chạy theo thứ tự:

1. **`01_benchmark_cleanup.ipynb`** — Tạo benchmark sạch từ raw data
   - Input: `data/benchmark_raw/test100_raw.jsonl`
   - Output: `data/benchmark_final/benchmark_final_v1.jsonl`, `fixed_demos_v1.jsonl`

2. **`02_prompt_pipeline_dev.ipynb`** — Validate pipeline trên dev set
   - Input: `data/dev_set_v1.jsonl`
   - Output: validation results, pipeline sanity check

3. **`03_main_experiments.ipynb`** — Chạy toàn bộ thí nghiệm
   - Chạy 5 methods (B0, B1, P1, A1, A2) × 100 câu
   - Tự động evaluate và tạo bảng kết quả
   - Output: `artifacts/runs/main/`, `artifacts/tables/`, `artifacts/figures/`

> **Lưu ý:** Notebook 03 mất ~20-30 phút do rate limit Groq. Hỗ trợ resume nếu bị gián đoạn.

### Cách 2: Dùng CLI

```bash
# Chạy từng method
python -m src.pipeline.runner \
  --method P1 \
  --benchmark data/benchmark_final/benchmark_final_v1.jsonl \
  --out-dir artifacts/runs/main/P1

# Các method khác: B0, B1, A1, A2
# A1/A2 reuse candidates từ P1 để tiết kiệm API:
python -m src.pipeline.runner \
  --method A1 \
  --benchmark data/benchmark_final/benchmark_final_v1.jsonl \
  --out-dir artifacts/runs/main/A1 \
  --reuse-from P1

# Resume nếu bị gián đoạn:
python -m src.pipeline.runner --method P1 ... --resume
```

### Chạy unit tests

```bash
pytest tests/ -v
```

### Chạy Streamlit demo app

```bash
streamlit run app/app.py
```

## Đánh giá (Evaluation)

Metric chính: **Execution Accuracy (EX)** — so sánh kết quả thực thi SQL của model với gold SQL.

- Hỗ trợ float tolerance, order-sensitive/insensitive comparison
- Hỗ trợ column subset/superset matching (model trả thêm/bớt cột phụ)
- Kết quả: `artifacts/tables/main_results.csv`, `artifacts/tables/main_eval.json`

## Cấu hình

Toàn bộ hyperparameters nằm trong `configs/protocol_v1.yaml`:

| Parameter | Giá trị | Mô tả |
|-----------|---------|-------|
| `seed` | 42 | Random seed cho reproducibility |
| `temperature_final` | 0.0 | Deterministic cho final SQL |
| `temperature_generate` | 0.7 | Diversity cho candidate generation |
| `max_tokens_final` | 1536 | Max tokens cho final SQL |
| `n_candidates` | 6 | Số candidates sinh ra mỗi câu |
| `bucket_target` | 1-1-1 | Mỗi difficulty level chọn 1 demo |

## Reproducibility

- **Seed cố định** (`seed=42`) + `temperature=0` cho final SQL → deterministic output
- Mỗi run lưu `run_config.yaml` ghi lại: prompt hashes, protocol version, git commit hash
- Predictions checkpoint vào `predictions.jsonl` — có thể resume bất cứ lúc nào

## Chi phí

- Groq Developer tier (miễn phí): 30 RPM, 8K TPM, 200K TPD
- Ước tính toàn bộ 5 methods × 100 câu: < $1
- Hard cap: `MAX_SPEND_USD=5.0` (cấu hình trong protocol)
