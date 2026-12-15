"""Verify an archived VeloPulse run offline and score the manually adjudicated findings."""
import argparse
import csv
from unittest.mock import Mock
import json
from pathlib import Path
from zipfile import ZipFile

from run_velopulse import GOLD, materials, usage_cost, bondscope, CaseRun
from case_package import participant_files
from review_service import ReviewService


def score(tp, fp, fn):
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    return dict(tp=tp, fp=fp, fn=fn, precision=precision, recall=recall,
                f1=2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else None)


def diff(originals, z):
    name = GOLD['mapping']['target']
    assert len(z.namelist()) == len(originals) + 2
    assert set(z.namelist()) == {'materials/'+f for f in originals} | {'OTK/manifest.json', 'OTK/report.html'}
    for other in originals.keys() - {name}:
        assert z.read('materials/'+other) == originals[other], other
    def table(raw):
        return list(csv.reader(raw.decode('utf-8-sig').splitlines(), strict=True))
    before, after = table(originals[name]), table(z.read('materials/'+name))
    assert before[0] == after[0] and len(before) == len(after)
    delta = []
    for line, (left, right) in enumerate(zip(before, after), 1):
        assert len(left) == len(right) == len(before[0])
        for key, a, b in zip(before[0], left, right):
            if a != b:
                delta.append([line, key, a, b])
    return delta


def evaluate(root, labels):
    root = root.resolve()
    bondscope.ROOT = root
    data = json.loads((root/'results.json').read_text())
    case = data['case']
    originals = materials()
    initial = CaseRun(case)
    assert participant_files(initial) == originals
    with ZipFile(root/'VeloPulse.zip') as z:
        assert set(z.namelist()) == set(originals) and all(z.read(n) == v for n,v in originals.items())
    reviewer = ReviewService(Mock(side_effect=AssertionError('Offline evaluation')), 'unused')
    report = reviewer.validated_report(case, 'VeloPulse')
    overview = data['overview']
    # The saved summary predates the user's ZIP approval. Match the report to
    # the current archive and require every non-approval metric to be identical.
    assert report['metrics'] == reviewer.overview(case)['metrics']
    assert all(report['metrics'][k] == metric for k, metric in overview['metrics'].items()
               if k != 'approved_drafts')
    assert not any(s['state'] == 'invalid' for s in report['sections'])
    references = set()
    for ref in report['references']:
        file, line = ref['file'], ref['line']
        assert initial.raw[file].decode('utf-8-sig').splitlines()[line-1] == ref['quote']
        references.add((file, line))
    with ZipFile(root/'output.zip') as z:
        edits = diff(originals, z)
        manifest = json.loads(z.read('OTK/manifest.json'))
        assert not manifest['publication_ready']
        assert manifest['stamp'] in z.read('OTK/report.html').decode()
        if overview['counts_complete']:
            assert manifest['stamp'] == GOLD['expected_stamp']
        else:
            assert manifest['stamp'] == 'ПРОВЕРКА НЕПОЛНАЯ'
        assert not manifest['text_changes']
        assert (report['counts']['approved_drafts'] == len(manifest['drafts'])
                and all(d['approved'] for d in manifest['drafts']))
    assert overview['counts']['draft_cells'] == len(edits)
    tp = sum(edit in GOLD['fixes'] for edit in edits)
    steps = data['state']['steps']
    runs = data['state']['runs']
    tools = []
    observations = []
    for mode, rid in runs.items():
        job = reviewer.get(rid)
        assert job['sources_current']
        outcome = job['result']['outcome']
        observations.append(dict(mode=mode, status=outcome['status'], stop=job['result']['stop_reason']))
        for step in job['result'].get('trace', []):
            tools.append(dict(tool=step['tool'], status=step['result'].get('status')))
    issues = []
    expected = {row[0] for row in GOLD['issues']}
    assert len(labels) == len(overview['findings'])
    matched = set()
    for f, label in zip(overview['findings'], labels):
        assert label in expected | {'FP'}
        if label != 'FP':
            assert not f.get('verification_pending') and label not in matched
            matched.add(label)
        refs = [(e['file'], e['line']) for e in f['evidence']]
        assert set(refs) <= references
        issues.append(dict(id=label, title=f['title'], explanation=f['text'], group=f['group'],
                           refs=[f'{n}:{i}' for n,i in refs],
                           observations=[(m['mode'], m['index']) for m in f['members']]))
    usage = {model: usage_cost([c for c in data['calls'] if c['model'] == model], model)
             for model in sorted(data['pricing'])}
    costs = [v['estimated_usd'] for v in usage.values()]
    duration = steps[-1]['at'] - steps[0]['at']
    if data.get('offline_test_driver'):
        assert not data['calls'] and observations[0]['mode'] == 'tables'
    return dict(assisted=data['assisted'], mapping_matches=data['mapping_matches'],
                offline_test_driver=data.get('offline_test_driver', False),
                errors=[{k:call[k] for k in ('model','error','status','code') if k in call}
                        for call in data['calls'] if 'error' in call],
                reported_usage_usd=round(sum(usage_cost([c for c in data['calls']
                                      if c['model']==m and c.get('usage')],m)['estimated_usd'] for m in usage),6),
                steps=[s['stage'] for s in steps], stop=steps[-1].get('stop_reason'),
                status=overview['status'], stamp=manifest['stamp'], publication_ready=manifest['publication_ready'],
                seconds_inventory_to_finish=round(duration,3), timings={k:round(v,3) for k,v in data['seconds'].items()},
                timing_note=data.get('notes'), api_calls=len(data['calls']), usage=usage,
                estimated_usd=None if None in costs else round(sum(costs),6), tools=tools,
                runs=observations, findings=issues,
                issue_metrics=score(len(matched),len(issues)-len(matched),len(expected-matched)),
                missed=sorted(expected-matched), applied=edits,
                fix_metrics=score(tp, len(edits)-tp, len(GOLD['fixes'])-tp),
                missing_edits=[e for e in GOLD['fixes'] if e not in edits],
                exact_report_references=len(references),
                participant_references=sum(not n.startswith('_otk_') for n,_ in references),
                originals_unchanged=True, other_files_unchanged=True, grouped_plans=len(overview['next_steps']))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--labels', nargs='*', help='Match grouped issues to oracle IDs or FP in presentation order')
    args = parser.parse_args()
    if args.labels is None:
        summary = json.loads((args.directory/'results.json').read_text())['overview']
        for i,f in enumerate(summary['findings']):
            print(i, f['title'], f['text'], [(e['file'], e['line']) for e in f['evidence']])
    else:
        print(json.dumps(evaluate(args.directory, args.labels), ensure_ascii=False, indent=2))
