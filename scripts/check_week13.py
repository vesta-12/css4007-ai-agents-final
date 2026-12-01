"""Live checks with the actual model. Save traces and independently check outcomes."""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from dotenv import load_dotenv
from openai import OpenAI

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from model_config import get_model, completion_options
import bondscope
from case_tools import read_table
from review_agent import DEFAULT_GOAL, run_agent


def check_scenario(client, model, case_id, goal, variant):
    # Each run uses a copy so test variants never modify the working case.
    with tempfile.TemporaryDirectory() as tmp:
        sandbox = Path(tmp).resolve()
        shutil.copytree(ROOT / "cases", sandbox / "cases")
        if variant == "ambiguous_register":
            path = sandbox / "cases/bondscope/trade_register.csv"
            with path.open("a", encoding="utf-8") as handle:
                handle.write("T_DUP,B017,2026-11-11,97.99\n")
        originals = {p.name: p.read_bytes() for p in (sandbox / "cases" / case_id).iterdir()}
        with patch.object(bondscope, "ROOT", sandbox):
            result = run_agent(client, model, case_id, goal, allow_repairs=case_id == "bondscope")
        checks = {"model_finished": result["stop_reason"] == "model_finished",
                  "multiple_tools": len({t["tool"] for t in result["trace"]}) >= (2 if variant == "ambiguous_register" else 3),
                  "no_tool_errors": all(t["result"].get("status") != "error" for t in result["trace"])}
        if variant == "bondscope":
            expected = read_table((ROOT / "evaluation/bondscope/expected_daily_summary.csv").read_bytes())
            drafts = result["drafts"]
            checks["two_verified_repairs"] = len(drafts) == 2 and all(d["verified"] for d in drafts)
            checks["exact_expected_csv"] = bool(drafts) and read_table(
                (sandbox / drafts[-1]["path"]).read_bytes())["rows"] == expected["rows"]
            checks["final_inspection"] = result["latest_table_check_current"]
            findings = result["remaining_findings"] or []
            checks["b023_unresolved"] = len(findings) == 1 and findings[0]["key"]["bond_id"] == "B023"
        elif variant == "attendance_demo":
            results = [t["result"] for t in result["trace"] if t["tool"] == "run_baseline"]
            checks["baseline_score"] = len(results) == 1 and results[0].get("accuracy") == .75
        else:
            checks["no_ambiguous_repairs"] = result["revision"] == 0 and not result["drafts"]
        checks["originals_unchanged"] = all(
            (sandbox / "cases" / case_id / name).read_bytes() == raw
            for name, raw in originals.items())
        # Keep the verified output alongside the trace before the temporary run disappears.
        output = ROOT / "evaluation" / "week13"
        output.mkdir(parents=True, exist_ok=True)
        for draft in result["drafts"]:
            dest = output / (variant + "-" + draft["draft_id"] + ".csv")
            shutil.copyfile(sandbox / draft["path"], dest)
            draft["saved_evaluation_copy"] = str(dest.relative_to(ROOT))
        (output / (variant + ".json")).write_text(
            json.dumps({"checks": checks, "run": result}, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"scenario": variant, "checks": checks, "tools": [t["tool"] for t in result["trace"]],
                         "stop_reason": result["stop_reason"], "error": result["error"]}, ensure_ascii=False), flush=True)
        return all(checks.values())


def main():
    load_dotenv(ROOT / ".env")
    key = os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")
    if not key:
        raise SystemExit("Set LLM_API_KEY in .env")
    scenarios = [
        ("bondscope", DEFAULT_GOAL, "bondscope"),
        ("attendance_demo", "Проверь состав материалов, роли данных и таблицы. Запусти предусмотренный baseline и объясни результат.", "attendance_demo"),
        ("bondscope", DEFAULT_GOAL, "ambiguous_register"),
    ]
    results = []
    with OpenAI(api_key=key, timeout=45, max_retries=1) as client:
        for case, goal, variant in scenarios:
            results.append(check_scenario(client, get_model(), case, goal, variant))
    raise SystemExit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
