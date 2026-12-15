"""Optional one-line replacements. The browser can only select sealed alternatives."""
from collections import defaultdict
import codecs
import re

from case_ingest import case_metadata
from case_tools import fingerprint
from evidence_audit import seal_references
from reconciliation_config import canonical, digest

TIME = re.compile(r'(?<![\d+:−-])(?:[01]\d|2[0-3]):[0-5]\d(?![\d:])')


def replacements(check, files):
    refs = [r for r in check['evidence'] if TIME.search(r['quote'])]
    # Only resolve a time when the two documents describe the same event with
    # the same date, time zone and label. Do not silently choose either source.
    if len(refs) == 2 and all(r['file'] in files for r in refs) and refs[0]['file'] != refs[1]['file']:
        times = [list(TIME.finditer(r['quote'])) for r in refs]
        if all(len(found) == 1 for found in times):
            a, b = [found[0] for found in times]
            left, right = [r['quote'] for r in refs]
            prefix = left[:a.start()]
            if (a.group() != b.group() and prefix == right[:b.start()] and
                    re.search(r'\b\d{4}\b', prefix) and re.search(r'сдач|дедлайн|deadline|submission', prefix, re.I)
                    and left[a.end():].split('.')[0] == right[b.end():].split('.')[0]
                    and re.search(r'UTC|GMT|[A-Z]\w+/\w+', left[a.end():].split('.')[0])):
                return [(r, r['quote'][:t.start()] + v + r['quote'][t.end():], v)
                        for r, t, v in [(refs[1], b, a.group()), (refs[0], a, b.group())]]
    target = check.get('target_file')
    review = check['semantic_review']
    if target not in files or not review.get('wording_ok') or not review.get('action_ok'):
        return []
    if refs:
        return []
    target_refs = [r for r in check['evidence'] if r['file'] == target]
    if len(target_refs) != 1:
        return []
    before = target_refs[0]['quote']
    proposed = check.get('proposed_wording', '').strip()
    match = re.fullmatch(r'(?:Предложение для ' + re.escape(target) + r':\s*)?«(.+)»\.?', proposed)
    if match:
        proposed = match.group(1)
    elif re.match(r'Предложени|Вариант|Заменить|Предлага', proposed, re.I):
        return []
    if (not proposed or proposed == before or len(proposed) > 1800 or
            any(s.lstrip().startswith(('#', '|', '>', '-', '*', '+', '<', '~', chr(96))) for s in (before, proposed)) or
            any(c in proposed for c in ['<','>','](', '://']) or
            any(ord(c) < 32 for c in proposed) or len(proposed.splitlines()) != 1):
        return []
    return [(target_refs[0], proposed, 'Включить в копию')]


def suggestions(run, record):
    if not record.get('sources_current') or record['state'] != 'finished':
        return []
    outcome = (record.get('result') or {}).get('outcome') or {}
    if outcome.get('status') not in ('checked', 'partial', 'needs_input'):
        return []
    original = {m['view'] for m in case_metadata(run.folder.parents[1], run.case_id).get('materials', [])
                if m['original'] == m['view']}
    files = {n for n in run.raw if n.lower().endswith(('.md', '.txt')) and not n.startswith('_otk_')
             and (not run.case_id.startswith('upload_') or n in original)}
    groups = []
    offered = set()
    try:
        checks = seal_references(outcome.get('document_checks', []), run)
    except (KeyError, TypeError, ValueError):
        return []
    for i, check in enumerate(checks):
        review = check.get('semantic_review') or {}
        if (check.get('semantic_status') != 'model_reviewed' or review.get('analysis_verdict') != 'supported'
                or check.get('status') != 'contradiction'):
            continue
        options = []
        for ref, after, label in replacements(check, files):
            option = dict(file=ref['file'], line=ref['line'], before=ref['quote'], after=after,
                          label=label, sha256=ref['source_sha256'])
            option['id'] = digest(canonical([record['run_id'], i, option]))
            options.append(option)
        if options:
            edits = frozenset((v['file'], v['line'], v['before'], v['after']) for v in options)
            if edits in offered:
                continue
            offered.add(edits)
            groups.append(dict(title=check['requirement'], index=i, options=options))
    return groups


def apply_selected(materials, groups, ids):
    if not isinstance(ids, list) or len(ids) > len(groups) or not all(isinstance(k, str) for k in ids):
        raise ValueError('Неверный выбор правок.')
    allowed = {option['id']: (group['index'], option) for group in groups for option in group['options']}
    if not set(ids) <= allowed.keys() or len({allowed[k][0] for k in ids}) != len(ids):
        raise ValueError('Выберите по одному актуальному варианту на замечание.')
    by_file = defaultdict(dict)
    for k in ids:
        _, change = allowed[k]
        file, line = change['file'], change['line']
        if file not in materials or fingerprint(materials[file]) != change['sha256'] or line in by_file[file]:
            raise ValueError('В одной строке конфликтуют правки или версия документа изменилась.')
        by_file[file][line] = change
    for file, changes in by_file.items():
        raw = materials[file]
        lines = raw.decode('utf-8-sig').splitlines(keepends=True)
        for number, change in changes.items():
            before = lines[number-1]
            if before.rstrip('\r\n') != change['before']:
                raise ValueError('Строка документа изменилась.')
            lines[number-1] = change['after'] + before[len(change['before']):]
        patched = ''.join(lines).encode('utf-8-sig' if raw.startswith(codecs.BOM_UTF8) else 'utf-8')
        actual = patched.decode('utf-8-sig').splitlines()
        if len(actual) != len(lines) or any(actual[i-1] != edit['after'] for i, edit in changes.items()):
            raise ValueError('Проверка исправленного документа не пройдена.')
        materials[file] = patched
    return [allowed[k][1] for k in ids]
