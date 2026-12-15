"""A conservative, read-only proposal. Only an organizer can activate this rule."""
import re
from pathlib import Path

import bondscope
from case_ingest import case_metadata
from reconciliation_config import preview, settings


def propose(run):
    info = settings(bondscope.ROOT, run.case_id)
    if info['locked'] or len(info['tables']) != 2 or info['configuration']:
        return None
    roles = {m['view']: m['role'] for m in case_metadata(bondscope.ROOT, run.case_id).get('materials', [])}
    passages = [{'file': file, 'line': i, 'quote': line}
                for file, raw in run.raw.items()
                if roles.get(file) in ('brief', 'dictionary') or Path(file).stem.lower() in ('brief', 'data_dictionary')
                for i, line in enumerate(raw.decode('utf-8-sig').splitlines(), 1)
                if 0 < len(line) < 1500]
    schemas = {t['file']: t['columns'] for t in info['tables']}
    refs = []

    def lines(pattern):
        return [r for r in passages if re.search(pattern, r['quote'], re.I)]

    def single(items):
        if not items or any(x != items[0] for x in items):
            raise ValueError('Ambiguous or missing mapping')
        return items[0]

    def columns(line, table):
        return [c for c in re.findall(r'\w+', line) if c in schemas[table]]

    def listed(pattern, table):
        found = [(ref, columns(ref['quote'].split('.')[0], table)) for ref in lines(pattern)]
        return [(r, cols) for r, cols in found if cols]

    try:
        authority = [(r, n) for r in lines(r'(?:подтверждающ\w*|первичн\w*) источник|authoritative source')
                     for n in schemas if n in r['quote'] and not re.search(r'\bне\b.{0,25}источник', r['quote'], re.I)]
        source = single([n for _, n in authority])
        target = next(n for n in schemas if n != source)
        refs.append(authority[0][0])
        key_lines = listed(r'полный ключ[^.]*:|full key[^.]*:', target)
        keys = single([k for _, k in key_lines])
        refs.append(key_lines[0][0])
        pairs = []
        for key in keys:
            matches = [(ref, match.group(1)) for ref in passages
                       if (match := re.search(r'\b' + re.escape(key) + r'\s*(?:↔|→|->|=)\s*(\w+)', ref['quote']))]
            mapped = single([col for _, col in matches] or ([key] if key in schemas[source] else []))
            if matches:
                refs.append(matches[0][0])
            pairs.append({'target': key, 'source': mapped})
        transfers = []
        for ref in lines(r'(?:заполн\w*|перенос\w*).{0,30}пуст\w*|fill.{0,20}empty'):
            sentence = ref['quote'].split('. ')[0]
            left = [c for c in columns(sentence, target) if c not in keys]
            right = [c for c in columns(sentence, source) if c not in [p['source'] for p in pairs]]
            if len(set(left)) == len(set(right)) == 1 and not re.search(r'нельзя|запрещ|не разреш|forbidden', sentence, re.I):
                transfers.append((ref, (left[0], right[0])))
        target_value, source_value = single([pair for _, pair in transfers])
        refs.append(transfers[0][0])
        trims = [(r, k) for r in lines(r'(?:разреш|можно|allowed).{0,70}(?:внешние пробелы|trim)')
                 for k in columns(r['quote'].split('. ')[0], target) if k in keys and target in r['quote']]
        trim = single([k for _, k in trims]) if trims else None
        if trims:
            refs.append(trims[0][0])
        identifiers = [(r, c) for r in lines(r'уникальн\w*|unique') for c in columns(r['quote'].split('.')[0], source)
                       if c.lower().endswith('_id') and c not in [p['source'] for p in pairs]]
        source_id = single([c for _, c in identifiers]) if identifiers else None
        if identifiers:
            refs.append(identifiers[0][0])
        sets = []
        for ref in lines(r'допустим|allowed values'):
            m = re.search(r'(?:допустим\w* (?:ровно )?(?:строковые )?(?:значения|статус(?:ы)?)|allowed values)\s*:?\s*'
                          r'([a-z0-9_-]+(?:(?:,\s*| (?:либо|или|и|or) )[a-z0-9_-]+)+)(?=[.;]|$)', ref['quote'], re.I)
            if m:
                sets.append((ref, re.split(r',\s*| (?:либо|или|и|or) ', m.group(1))))
        allowed = single([v for _, v in sets])
        refs.append(sets[0][0])
        data = dict(case_id=run.case_id, source=source, target=target, key_pairs=pairs,
                    source_id=source_id, target_value=target_value, source_value=source_value,
                    allowed_values=allowed, trim_column=trim, source_hashes=info['source_hashes'],
                    base_revision=info['base_revision'],
                    authority_note=f"{refs[0]['file']}:{refs[0]['line']} — {refs[0]['quote'].split('. ')[0]}")
        result = preview(bondscope.ROOT, data)
        if result['warnings']:
            return None
        result['evidence'] = list({(r['file'], r['line']): r for r in refs}.values())
        run.check_sources()
        return result
    except ValueError:
        # Missing, conflicting or invalid declarations never turn into permissions.
        return None
