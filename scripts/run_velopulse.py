"""Opt-in live evaluation on synthetic materials; keep private run state outside Git."""
import argparse
import base64
import hashlib
import io
import json
import os
import shutil
from pathlib import Path
import sys
import tempfile
from time import monotonic, sleep
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from dotenv import load_dotenv
import bondscope
from benchmark_documents import usage_cost, PRICES
from case_flow import CaseFlow
from case_ingest import import_case, unpack_materials
from case_package import offer, package
from case_tools import CaseRun
from inbox_server import create_service

DATA = ROOT / 'evaluation/week16/velopulse'
GOLD = json.loads((DATA / 'oracle.json').read_text(encoding='utf-8'))


def materials():
    return {p.name: p.read_bytes() for p in sorted((DATA / 'materials').iterdir()) if p.is_file()}


def ingest(root, files):
    buffer = io.BytesIO()
    with ZipFile(buffer, 'w', ZIP_DEFLATED) as z:
        for name, raw in files.items():
            z.writestr(name, raw)
    (root / 'VeloPulse.zip').write_bytes(buffer.getvalue())
    incoming = unpack_materials(dict(content=base64.b64encode(buffer.getvalue()).decode()))['files']
    roles = {'brief.md': 'brief', 'data_dictionary.md': 'dictionary', 'rubric.md': 'rubric'}
    for f in incoming:
        f['role'] = roles.get(f['name'], 'data' if f['name'].endswith('.csv') else 'attachment')
    return import_case(root, dict(name='VeloPulse', files=incoming))['id']


def approved(suggestion):
    rule = suggestion['configuration']
    return not suggestion['warnings'] and all(rule.get(k) == v for k, v in GOLD['mapping'].items())


def meter(service, log):
    factory = service.client_factory
    calls = []

    def instrument():
        client = factory()
        original = client.chat.completions.create

        def request(**kwargs):
            model = kwargs['model']
            if model not in PRICES or len(calls) >= 28:
                raise RuntimeError('Unexpected model or exceeded evaluation budget')
            entry = dict(model=model)
            calls.append(entry)
            start = monotonic()
            try:
                response = original(**kwargs)
                entry['usage'] = response.usage.model_dump() if response.usage else None
                entry['resolved_model'] = response.model
                return response
            except Exception as exc:
                entry.update(error=type(exc).__name__, status=getattr(exc, 'status_code', None), code=getattr(exc, 'code', None))
                headers = getattr(getattr(exc, 'response', None), 'headers', {})
                if headers.get('retry-after'):
                    entry['retry_after'] = headers['retry-after']
                raise
            finally:
                entry['seconds'] = round(monotonic() - start, 3)
                with log.open('a') as f:
                    print(json.dumps(entry), file=f)
                print(model, entry.get('error', 'ok'), entry['seconds'], flush=True)

        client.chat.completions.create = request
        return client

    service.client_factory = instrument
    return calls


def wait(flow, case):
    until = monotonic() + 720
    while monotonic() < until:
        state = flow.status(case)
        if state['state'] != 'running' and flow.reviews.flow_owner is None:
            return state
        sleep(.05)
    raise TimeoutError('Evaluation time limit')


def retry_tables(root, previous, offline=False):
    # Reproduce the UI's focused retry without overwriting the interrupted trial.
    prior = json.loads((previous / 'results.json').read_text())
    case = prior['case']
    if not prior['assisted'] or prior['overview']['status'] != 'partial':
        raise ValueError('Expected an interrupted assisted review')
    for folder in ('cases', '.private'):
        shutil.copytree(previous / folder, root / folder)
    for name in ('VeloPulse.zip', 'case.txt'):
        shutil.copyfile(previous / name, root / name)
    bondscope.ROOT = root
    from case_package import participant_files
    from reconciliation_config import settings
    if participant_files(CaseRun(case)) != materials() or not approved(
            dict(configuration=settings(root, case)['configuration'], warnings=[])):
        raise ValueError('Material or mapping differs from frozen case')
    service = create_service()
    before = service.overview(case)
    if not any(r['mode']=='tables' and r.get('status') in ('partial', 'failed') for r in before['reviews']):
        raise ValueError('No incomplete table stage')
    if offline:
        # Isolated integration test: the existing suite's driver selects calls;
        # dispatch, verification, draft generation, aggregation and export are real.
        sys.path.insert(0, str(ROOT / 'tests'))
        from test_review_workflow import AdaptiveTestClient
        service.client_factory = AdaptiveTestClient
        service.model = 'OFFLINE_TEST_DRIVER'
        calls = []
    else:
        calls = meter(service, root / 'usage.jsonl')
    flow = CaseFlow(service)
    start = monotonic()
    flow.start(case, allow_repairs=True, focused_retry=True)
    state = wait(flow, case)
    if state['plan'] != ['tables']:
        raise ValueError('Unexpected retry route')
    finish(root, service, case, state, materials(), True, False, calls, start, start, offline)


def run(root, assisted=False):
    bondscope.ROOT = root
    service = create_service()
    calls = meter(service, root / 'usage.jsonl')
    flow = CaseFlow(service)
    files = materials()
    start = monotonic()
    case = ingest(root, files)
    (root / 'case.txt').write_text(case)
    imported = monotonic()
    from mapping_proposal import propose
    from reconciliation_config import preview
    inferred = propose(CaseRun(case))
    if assisted:
        # Simulated organizer supplies just the missed trim permission, with no
        # issue labels, answers or proposed cell changes provided to either model.
        config = dict(inferred['configuration'], trim_column='dock_code')
        amended = preview(root, config)
        if not approved(amended):
            raise ValueError('Unexpected mapping: refuse automatic approval')
        service.configure(dict(configuration=config, preview_id=amended['preview_id'],
                               confirmed_authority=True))
    flow.start(case, allow_repairs=True)
    state = wait(flow, case)
    correct = bool(inferred and approved(inferred))
    print('Mapping:', state['state'], 'matches oracle:', correct, flush=True)
    if state['state'] == 'waiting':
        flow.resume(case, state['flow_id'], state['suggestion']['preview_id'] if correct else 'skip')
        state = wait(flow, case)
    finish(root, service, case, state, files, assisted, correct, calls, start, imported)


def finish(root, service, case, state, files, assisted, correct, calls, start, imported, offline=False):
    analyzed = monotonic()
    summary = service.overview(case)
    proposal = offer(service, CaseRun(case), summary)
    if state['state'] == 'finished' and any(r['state'] == 'finished' for r in summary['reviews']):
        (root / 'output.zip').write_bytes(package(service, case, 'VeloPulse', proposal['token'], bool(proposal['drafts'])))
    end = monotonic()
    results = dict(case=case, state=state, assisted=assisted, offline_test_driver=offline, mapping_matches=correct, overview=summary,
                   original_hashes={k:hashlib.sha256(v).hexdigest() for k,v in files.items()},
                   seconds=dict(ingest=imported-start, workflow=analyzed-imported,
                                export=end-analyzed, total=end-start),
                   pricing={m: usage_cost([c for c in calls if c['model']==m], m)
                            for m in sorted({c['model'] for c in calls})}, calls=calls)
    (root / 'results.json').write_text(json.dumps(results, ensure_ascii=False, indent=2))
    print('Finished:', state['state'], summary['status'], summary['counts'], results['seconds'], flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--live', action='store_true', help='Make API calls using the project models')
    mode.add_argument('--offline-tools', action='store_true', help='Test tools only with a deterministic driver on an interrupted trial')
    parser.add_argument('--assisted', action='store_true', help='Separate trial: organizer confirms trimming dock_code')
    parser.add_argument('--retry-tables', type=Path, help='Retry only an interrupted assisted table stage in a fresh directory')
    parser.add_argument('--env', type=Path, default=ROOT/'.env')
    args = parser.parse_args()
    if args.live:
        load_dotenv(args.env)
        if not (os.getenv('LLM_API_KEY') or os.getenv('OPENAI_API_KEY')):
            parser.error('No API credential configured')
    elif not args.retry_tables:
        parser.error('Offline replay requires --retry-tables')
    if args.assisted and args.retry_tables:
        parser.error('Choose a fresh assisted run or a retry, not both')
    parent = ROOT/'.private/evaluation'
    parent.mkdir(parents=True, exist_ok=True)
    prefix = 'velopulse-' if args.live else 'offline-tools-'
    run_dir = Path(tempfile.mkdtemp(prefix=prefix, dir=parent)).resolve()
    print(run_dir, flush=True)
    if args.retry_tables:
        previous = args.retry_tables.resolve()
        if previous.parent != parent.resolve() or not previous.name.startswith('velopulse-'):
            parser.error('Choose a previous VeloPulse run directory')
        retry_tables(run_dir, previous, args.offline_tools)
    else:
        run(run_dir, args.assisted)
