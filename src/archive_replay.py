"""Revalidate saved CSV repairs with current runtime rules, without model calls or writes."""
import copy
import json

from case_tools import CaseRun, fingerprint, table_bytes
from review_agent import tools_for, validate
from review_result import structured_result


def restore(record, *, require_export=True):
    result = record.get('result') or {}
    if (record['mode'] != 'tables' or record['state'] != 'finished' or
            result.get('stop_reason') != 'model_finished' or
            (require_export and not result.get('outcome', {}).get('export_eligible'))):
        raise ValueError('No completed exportable review')
    run = CaseRun(record['case_id'])
    version = record.get('reconciliation_version', 1)
    if type(version) is not int or version not in (1, 2, 3):
        raise ValueError('Unsupported reconciliation version')
    run.reconciliation_version = version
    if ((not run.profile and run.case_id != 'attendance_demo') or record.get('source_hashes') !=
            {name: fingerprint(raw) for name, raw in run.raw.items()} or
            record.get('profile_hash') != fingerprint(json.dumps(
                run.profile, sort_keys=True, ensure_ascii=False).encode())):
        raise ValueError('Sources or reconciliation rules changed')
    run.run_id = record['run_id']
    if result.get('run_id') != run.run_id or result.get('case_id') != run.case_id:
        raise ValueError('Archived result identity mismatch')
    trace = result.get('trace')
    if not isinstance(trace, list) or not 1 <= len(trace) <= 24:
        raise ValueError('Invalid archived trace')
    schemas = {t['function']['name']: t['function']['parameters'] for t in tools_for(run.case_id)}
    for event in trace:
        name, saved = event['tool'], event['result']
        if name not in schemas or not isinstance(saved, dict):
            raise ValueError('Invalid archived tool result')
        if saved.get('status') == 'error':
            continue
        if name not in ('inspect_table', 'repair_table', 'run_baseline'):
            continue
        args = event['arguments']
        validate(args, schemas[name])
        if name == 'inspect_table':
            actual = run.inspect_table(args['table_ids'], args['key'])
        elif name == 'run_baseline':
            actual = run.run_baseline(args['train_id'], args['validation_id'], args['target'], args['metric'])
        else:
            actual = run.repair_table(args['finding_id'], args['rule'], persist=False, batch=version >= 3)
        if actual != saved:
            raise ValueError('Archived step no longer matches runtime validation')
        run.trace.append(dict(event, result=actual))
    outcome = structured_result(run, 'model_finished')
    if (require_export and not outcome['export_eligible']) or outcome != result['outcome']:
        raise ValueError('Archived outcome differs from revalidated repairs')
    run.check_sources()
    # Check exact bytes and headers as well as rows; reject modified CSV files.
    import bondscope
    for draft in outcome['drafts']:
        path = bondscope.ROOT / draft['path']
        expected = bondscope.ROOT / '.private/runs' / run.run_id / (draft['draft_id'] + '.csv')
        if path != expected or path.resolve() != path or path.stat().st_size > 512000:
            raise ValueError('Invalid archived draft path')
        raw = path.read_bytes()
        if fingerprint(raw) != draft['sha256'] or raw != table_bytes(run.table(draft['file'])):
            raise ValueError('Archived CSV differs from revalidated repairs')
    return {'run': run, **{k: copy.deepcopy(record[k]) for k in (
        'created_at', 'state', 'mode', 'stage', 'events', 'result', 'decisions', 'error')},
        'history_saved': True}
