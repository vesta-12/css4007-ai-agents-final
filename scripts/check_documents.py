"""Live development evaluation; expected citations are separate from case materials."""
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from model_config import get_model, completion_options
from case_tools import CaseRun
from document_review import review_documents


def evaluate(result, control=False):
    checks = result["outcome"]["document_checks"]
    def cited(check, status, refs):
        return check["status"] in status and set(refs).issubset(
            {f'{r["file"]}:{r["line"]}' for r in check["evidence"]})
    stages = {s["id"] for s in result["outcome"].get("review_stages", []) if s["state"] == "completed"}
    coverage = result["outcome"].get("coverage", {})
    common = {"finished": result["stop_reason"] == "model_finished",
              "not_publication_approval": not result["outcome"]["publication_ready"],
              "no_applied_edits": all(not c["applied"] for c in checks),
              "all_review_stages": {"requirements", "examples", "consistency"}.issubset(stages),
              "complete_source_coverage": bool(coverage) and all(v == "read" for v in coverage.values())}
    if control:
        sources = {r["file"] for c in checks if c["status"] == "supported" for r in c["evidence"]}
        return {**common, "no_false_issues": result["outcome"]["issue_count"] == 0 and all(c["status"] == "supported" for c in checks),
                "requirements_reviewed": {"brief.md", "rubric.md"}.issubset(sources)}
    expected = {
        "missing_inputs": lambda c: c["status"] == "missing_input" and {"availability.csv", "skills.csv"}.issubset(c["missing_materials"]),
        "format_conflict": lambda c: cited(c, ["contradiction"], ["brief.md:8", "rubric.md:6"]),
        "undefined_objective": lambda c: cited(c, ["ambiguous", "contradiction", "missing_input"], ["brief.md:4", "rubric.md:5"]),
        "uniqueness_violation": lambda c: cited(c, ["contradiction"], ["data_dictionary.md:5", "checkins.csv:3", "checkins.csv:4"]),
    }
    issues = [c for c in checks if c["status"] != "supported"]
    return {**common, **{name: any(matches(c) for c in issues) for name, matches in expected.items()},
            "no_unexpected_issues": all(any(matches(c) for matches in expected.values()) for c in issues),
            "actionable_findings": all(bool(c["action"].strip()) for c in issues)}


def diagnostics(result):
    """Presentation indicators, not evidence of correctness or required defects."""
    checks = result["outcome"]["document_checks"]
    return {"supported_count": sum(c["status"] == "supported" for c in checks),
            "wording_proposal": any(c["proposed_wording"] for c in checks),
            "optional_scope_explicit": any(c["status"] == "supported" and
                any(r["file"] == "brief.md" and r["line"] == 13 for r in c["evidence"]) for c in checks)}


def main():
    load_dotenv(ROOT / ".env")
    key = os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")
    if not key:
        raise SystemExit("Set LLM_API_KEY in .env")
    results = []
    with OpenAI(api_key=key, timeout=90, max_retries=1) as client:
        for case in ("shift_planner", "shift_planner_control"):
            run = CaseRun(case)
            result = review_documents(client, get_model(), run)
            checks = evaluate(result, control=case.endswith("control"))
            checks["sources_unchanged"] = all((run.folder / n).read_bytes() == b for n, b in run.raw.items())
            target = ROOT / "evaluation/week14" / (case + "-documents.json")
            target.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            results.append({"case": case, "checks": checks, "diagnostics": diagnostics(result)})
            print(json.dumps(results[-1], ensure_ascii=False, indent=2), flush=True)
    (ROOT / "evaluation/week14/document-evaluation.json").write_text(json.dumps(results, indent=2))
    if not all(all(r["checks"].values()) for r in results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
