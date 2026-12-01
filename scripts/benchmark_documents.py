"""Bounded, logged document reviews of explicitly supplied local case bundles."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace

from dotenv import load_dotenv
from openai import OpenAI

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from case_tools import CaseRun
from document_review import review_documents
from document_review_direct import review_documents_direct
from document_quality import review_documents_quality
from model_config import completion_options, task_model

PRICES = {"gpt-5.6-luna": (0.20, 0.02, 1.20), "gpt-5.6-terra": (2.00, 0.20, 12.00)}


def usage_cost(responses, model):
    totals = dict(input_tokens=0, cached_input_tokens=0, cache_write_tokens=0, output_tokens=0, reasoning_tokens=0)
    missing = 0
    for response in responses:
        usage = response.get("usage")
        if not usage:
            missing += 1
            continue
        detail = usage.get("prompt_tokens_details") or {}
        p, c, w = usage["prompt_tokens"], detail.get("cached_tokens", 0), detail.get("cache_write_tokens", 0)
        if not 0 <= c + w <= p:
            raise ValueError("Unexpected cache token accounting")
        totals["input_tokens"] += p
        totals["cached_input_tokens"] += c
        totals["cache_write_tokens"] += w
        totals["output_tokens"] += usage["completion_tokens"]
        totals["reasoning_tokens"] += (usage.get("completion_tokens_details") or {}).get("reasoning_tokens", 0)
    input_rate, cache_rate, output_rate = PRICES[model]
    ordinary = totals["input_tokens"] - totals["cached_input_tokens"] - totals["cache_write_tokens"]
    estimate = (ordinary * input_rate + totals["cached_input_tokens"] * cache_rate +
                totals["cache_write_tokens"] * input_rate * 1.25 + totals["output_tokens"] * output_rate) / 1_000_000
    return {**totals, "estimated_usd": round(estimate, 6) if not missing else None, "responses_without_usage": missing,
            "pricing_basis": "Standard text rates checked 2026-12-01; cache writes 1.25x; reasoning already included in output. Estimate, not invoice; excludes unreported failed requests."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True, choices=["decentrathon_support", "femtech_buildathon"])
    parser.add_argument("--model", required=True, choices=list(PRICES))
    parser.add_argument("--strategy", choices=["staged", "single_pass", "grounded", "quality"], default="staged")
    args = parser.parse_args()
    load_dotenv(ROOT / ".env", override=False)
    run = CaseRun(args.case)
    private = ROOT / ".private"
    manifest_path = private / "imports" / args.case / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    if set(run.raw) != set(manifest["views"]) or any(not name.endswith(".md") or
            hashlib.sha256(raw).hexdigest() != manifest["views"][name]["sha256"] for name, raw in run.raw.items()):
        raise ValueError("Bundle differs from the inspected Markdown views; stop before API call")
    reference = private / "evaluation" / args.case / "reference-v1.json"
    expected = reference.with_suffix(".sha256").read_text().split()[0]
    if hashlib.sha256(reference.read_bytes()).hexdigest() != expected:
        raise ValueError("Frozen reference changed")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    folder = private / "evaluation" / args.case / (stamp + "-" + args.model)
    folder.mkdir(parents=True, exist_ok=False)
    strategy_file = "document_review.py" if args.strategy == "staged" else "document_quality.py" if args.strategy == 'quality' else "document_review_direct.py"
    metadata = {"case_id": args.case, "model": args.model, "strategy": args.strategy, "reference_in_request": False,
                "raw_ticket_records_in_request": False, "reference_sha256": expected,
                "manifest_sha256": hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
                "review_code_sha256": hashlib.sha256((ROOT / "src/document_review.py").read_bytes()).hexdigest(),
                "strategy_code_sha256": hashlib.sha256((ROOT / "src" / strategy_file).read_bytes()).hexdigest(),
                "facts_code_sha256": hashlib.sha256((ROOT / "src/document_facts.py").read_bytes()).hexdigest() if args.strategy == "grounded" else None,
                "actual_completion_options": ([completion_options(args.model, 6500), completion_options(args.model, 10000)] if args.strategy == "staged" else [completion_options(args.model, 10000)]),
                "stage_options": completion_options(args.model, 6500), "audit_options": completion_options(args.model, 10000)}
    if args.strategy == 'quality':
        metadata['model_policy'] = {t: task_model(t) for t in ('verification', 'correction')}
        metadata['component_hashes'] = {n: hashlib.sha256((ROOT / 'src' / n).read_bytes()).hexdigest()
                                       for n in ('document_review_direct.py', 'evidence_audit.py', 'model_config.py', 'document_facts.py')}
    (folder / "metadata.json").write_text(json.dumps(metadata, indent=2))
    responses, events = [], []
    started = time.monotonic()

    def emit(event):
        events.append(dict(event, seconds=round(time.monotonic() - started, 2)))
        (folder / "events.json").write_text(json.dumps(events, indent=2))
        print(json.dumps({"model": args.model, "case": args.case, **events[-1]}), flush=True)

    summary = dict(metadata, status="running")
    try:
        with OpenAI(api_key=os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY"), timeout=180, max_retries=0) as client:
            class Logged:
                def create(self, **kwargs):
                    response = client.chat.completions.create(**kwargs)
                    data = response.model_dump()
                    data['requested_model'] = kwargs['model']
                    responses.append(data)
                    (folder / f"response-{len(responses)}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2))
                    return response
            reviewer = review_documents if args.strategy == "staged" else review_documents_quality if args.strategy == 'quality' else review_documents_direct
            options = {"grounded": True} if args.strategy == "grounded" else {}
            result = reviewer(SimpleNamespace(chat=SimpleNamespace(completions=Logged())), args.model, run, emit, **options)
        run.check_sources()
        (folder / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))
        summary.update(status="completed", source_files_unchanged=True, reported_issues=result["outcome"]["issue_count"])
    except Exception as exc:
        summary.update(status="failed", error=type(exc).__name__, detail=str(exc) if isinstance(exc, ValueError) else "Provider or IO failure")
    grouped = {model: usage_cost([r for r in responses if r['requested_model'] == model], model)
               for model in {r['requested_model'] for r in responses}}
    complete_usage = all(v['estimated_usd'] is not None for v in grouped.values())
    usage = usage_cost(responses, args.model)
    usage['estimated_usd'] = round(sum(v['estimated_usd'] for v in grouped.values()), 6) if complete_usage else None
    summary.update(seconds=round(time.monotonic() - started, 2), model_calls=len(responses), usage=usage, usage_by_model=grouped)
    (folder / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    print(json.dumps({"saved": str(folder), **summary}, ensure_ascii=False), flush=True)
    return 0 if summary["status"] == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
