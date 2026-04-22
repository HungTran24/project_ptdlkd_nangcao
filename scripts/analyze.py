#!/usr/bin/env python3
"""
CLI entry point for AI experiment Inspector.
Tools to compare runs and dump detailed markdown reports for failed questions.
"""

import argparse
import sys
from pathlib import Path

# Thêm root vào sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.tools.inspector.core import compare_runs, build_inspection_report, load_predictions

def cmd_compare(args):
    print(f"Comparing {args.base} (run: {args.base_run}) vs {args.target} (run: {args.target_run})")
    try:
        res = compare_runs(args.base, args.target, args.base_run, args.target_run)
        
        print("\n--- Summary ---")
        print(f"Both Correct: {len(res['both_correct'])}")
        print(f"Base Only ({args.base} won): {len(res['base_only'])}")
        print(f"Target Only ({args.target} won): {len(res['target_only'])}")
        print(f"Both Wrong: {len(res['both_wrong'])}")
        
        if res["base_only"]:
            print(f"\nDiscordant: Base Only ({args.base} won):")
            print(" ".join(res["base_only"]))
            
        if res["target_only"]:
            print(f"\nDiscordant: Target Only ({args.target} won):")
            print(" ".join(res["target_only"]))
            
    except Exception as e:
        print(f"Error during compare: {e}")

def cmd_inspect(args):
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    
    for qid in args.qids:
        report = build_inspection_report(args.method, qid, args.run)
        out_path = out_dir / f"report_{args.method}_{qid}.md"
        out_path.write_text(report, encoding="utf-8")
        print(f"Report for {qid} written to {out_path}")

def cmd_cross_inspect(args):
    """Finds discordant questions and dumps reports for all of them automatically."""
    print(f"Cross-inspecting {args.base} vs {args.target}...")
    res = compare_runs(args.base, args.target, args.base_run, args.target_run)
    
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    
    qids_to_dump = []
    if args.type == "base_won":
        qids_to_dump = res["base_only"]
    elif args.type == "target_won":
        qids_to_dump = res["target_only"]
    elif args.type == "both_wrong":
        qids_to_dump = res["both_wrong"]
    elif args.type == "all":
        qids_to_dump = res["base_only"] + res["target_only"]
    
    print(f"Found {len(qids_to_dump)} questions matching '{args.type}'. Dumping reports...")
    
    for qid in qids_to_dump:
        # Dump report for Target to see why it failed
        report = build_inspection_report(args.target, qid, args.target_run)
        out_path = out_dir / f"report_{args.target}_vs_{args.base}_{qid}.md"
        out_path.write_text(report, encoding="utf-8")
        print(f"  -> {out_path}")

def main():
    parser = argparse.ArgumentParser(description="AI Experiment Inspector Tool")
    subparsers = parser.add_subparsers(dest="command", required=True)
    
    # 1. Compare
    p_comp = subparsers.add_parser("compare", help="Compare two methods")
    p_comp.add_argument("--base", required=True, help="Base method (e.g., B1)")
    p_comp.add_argument("--target", required=True, help="Target method (e.g., P1)")
    p_comp.add_argument("--base-run", default="latest", help="Base run ID")
    p_comp.add_argument("--target-run", default="latest", help="Target run ID")
    
    # 2. Inspect
    p_insp = subparsers.add_parser("inspect", help="Generate detailed report for QIDs")
    p_insp.add_argument("method", help="Method to inspect (e.g., P1)")
    p_insp.add_argument("qids", nargs="+", help="List of QIDs (e.g., T066 T098)")
    p_insp.add_argument("--run", default="latest", help="Run ID")
    p_insp.add_argument("--out-dir", default="artifacts/analysis", help="Output directory")
    
    # 3. Cross Inspect
    p_cx = subparsers.add_parser("cross-inspect", help="Auto-dump discordant cases")
    p_cx.add_argument("--base", required=True, help="Base method (e.g., B1)")
    p_cx.add_argument("--target", required=True, help="Target method (e.g., P1)")
    p_cx.add_argument("--type", choices=["base_won", "target_won", "both_wrong", "all"], default="base_won", help="Which subset to dump")
    p_cx.add_argument("--base-run", default="latest", help="Base run ID")
    p_cx.add_argument("--target-run", default="latest", help="Target run ID")
    p_cx.add_argument("--out-dir", default="artifacts/analysis", help="Output directory")
    
    args = parser.parse_args()
    
    if args.command == "compare":
        cmd_compare(args)
    elif args.command == "inspect":
        cmd_inspect(args)
    elif args.command == "cross-inspect":
        cmd_cross_inspect(args)

if __name__ == "__main__":
    main()
