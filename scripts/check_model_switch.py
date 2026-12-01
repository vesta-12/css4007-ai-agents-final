"""Evaluate the selected model on the two fully synthetic ShiftPlanner fixtures.

Only these fictional cases are allowed here. No external challenge materials,
private ticket datasets or evaluation answers are included in model requests.
Each invocation preserves its results in a new directory.
"""
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from case_tools import CaseRun
from document_review import review_documents
from model_config import get_model
from check_documents import evaluate, diagnostics


def main():
    load_dotenv(ROOT / ".env", override=False)
    model = get_model()
    destination = ROOT / "evaluation/week14/model-switch" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    destination.mkdir(parents=True, exist_ok=False)
    summaries = []
    with OpenAI(api_key=os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY"), timeout=180, max_retries=1) as client:
        for case_id in ("shift_planner", "shift_planner_control"):
            run = CaseRun(case_id)
            started = time.monotonic()
            events = []

            def progress(event):
                events.append(dict(event, elapsed_seconds=round(time.monotonic() - started, 2)))
                (destination / (case_id + "-events.json")).write_text(json.dumps(events, indent=2))
                print(json.dumps({"case": case_id, **events[-1]}), flush=True)

            try:
                result = review_documents(client, model, run, progress)
                run.check_sources()
                (destination / (case_id + ".json")).write_text(json.dumps(result, ensure_ascii=False, indent=2))
                checks = evaluate(result, control=case_id.endswith("control"))
                checks["sources_unchanged"] = True
                summary = {"case": case_id, "model": model, "checks": checks,
                           "evaluation_revision": 2, "diagnostics": diagnostics(result),
                           "issues": result["outcome"]["issue_count"],
                           "seconds": round(time.monotonic() - started, 2)}
            except Exception as exc:
                summary = {"case": case_id, "model": model, "error": type(exc).__name__,
                           "detail": str(exc) if isinstance(exc, ValueError) else "Provider request failed"}
            summaries.append(summary)
            (destination / "summary.json").write_text(json.dumps(summaries, ensure_ascii=False, indent=2))
            print(json.dumps(summary, ensure_ascii=False), flush=True)
    print("Saved: " + str(destination), flush=True)
    return 0 if all(s.get("checks") and all(s["checks"].values()) for s in summaries) else 1


if __name__ == "__main__":
    raise SystemExit(main())
