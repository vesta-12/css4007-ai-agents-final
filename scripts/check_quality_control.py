"""Live negative control for document routing; never changes the synthetic fixture."""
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
sys.path.insert(0, str(ROOT / 'src'))
from case_tools import CaseRun
from document_quality import review_documents_quality
from report_snapshot import report_snapshot
from model_config import task_model
from benchmark_documents import usage_cost


def main():
    load_dotenv(ROOT / '.env', override=False)
    folder = ROOT / 'evaluation/week14' / ('quality-control-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
    folder.mkdir(parents=True, exist_ok=False)
    run, responses, started = CaseRun('shift_planner_control'), [], time.monotonic()
    with OpenAI(api_key=os.getenv('LLM_API_KEY') or os.getenv('OPENAI_API_KEY'), timeout=180, max_retries=0) as client:
        class Logged:
            def create(self, **kwargs):
                response = client.chat.completions.create(**kwargs)
                data = response.model_dump(); data['requested_model'] = kwargs['model']
                responses.append(data)
                (folder / f'response-{len(responses)}.json').write_text(json.dumps(data, ensure_ascii=False, indent=2))
                return response
        result = review_documents_quality(SimpleNamespace(chat=SimpleNamespace(completions=Logged())),
                                          task_model('analysis'), run, lambda e: print(e, flush=True))
    run.check_sources()
    (folder / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2))
    (folder / 'report-snapshot.json').write_text(json.dumps(report_snapshot(result, run), ensure_ascii=False, indent=2))
    outcome = result['outcome']
    passed = outcome['issue_count'] == 0 and outcome['status'] == 'checked' and not outcome['verification_error']
    costs = {m: usage_cost([r for r in responses if r['requested_model'] == m], m) for m in {r['requested_model'] for r in responses}}
    summary = {'case_id': run.case_id, 'passed': passed, 'seconds': round(time.monotonic() - started, 2),
               'issues': outcome['issue_count'], 'unresolved': outcome['unresolved_count'], 'status': outcome['status'],
               'usage_by_model': costs, 'source_files_unchanged': True,
               'component_hashes': {n: hashlib.sha256((ROOT / 'src' / n).read_bytes()).hexdigest()
                                    for n in ('document_quality.py', 'evidence_audit.py', 'document_review_direct.py', 'model_config.py')}}
    (folder / 'summary.json').write_text(json.dumps(summary, indent=2))
    print(json.dumps({'saved': str(folder), **summary}), flush=True)
    return 0 if passed else 1


if __name__ == '__main__':
    raise SystemExit(main())
