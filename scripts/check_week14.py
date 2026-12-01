"""Run the real model on the complex development fixture and check its exact output."""
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from model_config import get_model, completion_options
import bondscope
from review_agent import DEFAULT_GOAL, run_agent


def main():
    load_dotenv(ROOT / ".env")
    key = os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")
    if not key:
        raise SystemExit("Set LLM_API_KEY in .env")
    case = "volunteer_complex"
    folder = ROOT / "cases" / case
    before = {m["file"]: (folder / m["file"]).read_bytes() for m in bondscope.list_materials(case)}
    model = get_model()
    with OpenAI(api_key=key, timeout=45, max_retries=1) as client:
        result = run_agent(client, model, case, DEFAULT_GOAL, max_steps=20,
                           max_calls=24, allow_repairs=True)
    outcome = result["outcome"]
    draft = outcome["drafts"][0] if len(outcome["drafts"]) == 1 else None
    checks = {
        "execution_finished": result["stop_reason"] == "model_finished",
        "needs_organizer_input": outcome["status"] == "needs_input",
        "three_cell_edits": outcome["changed_cells"] == 3,
        "eleven_remaining_findings": outcome["unresolved_count"] == 11,
        "reinspection_current": outcome["reconciliation_current"],
        "not_publication_ready": not outcome["publication_ready"],
        "exact_expected_csv": bool(draft and (ROOT / draft["path"]).read_bytes() ==
                                   (ROOT / "evaluation/volunteer_complex/expected_assignments.csv").read_bytes()),
        "sources_unchanged": all((folder / name).read_bytes() == raw for name, raw in before.items()),
        "dependency_recommendation": any(r["reason"] == "blocked_by_key_normalization" for r in outcome["recommendations"]),
    }
    output = ROOT / "evaluation/week14"
    output.mkdir(exist_ok=True)
    (output / "complex-live.json").write_text(json.dumps({"checks": checks, "run": result}, ensure_ascii=False, indent=2), encoding="utf-8")
    if draft:
        (output / "complex-live-draft.csv").write_bytes((ROOT / draft["path"]).read_bytes())
    print(json.dumps({"model": model, "checks": checks, "tool_calls": result["tool_calls"]}, ensure_ascii=False, indent=2))
    if not all(checks.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
