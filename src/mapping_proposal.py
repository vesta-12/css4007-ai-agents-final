"""A conservative, read-only proposal. Only an organizer can activate this rule."""
import re
from pathlib import Path

import bondscope
from case_ingest import case_metadata
from schema_inference import shared_rule, veto
from reconciliation_config import preview, settings


class MissingRule(ValueError):
    """Absent declarations may use a shared key. Contradictions never may."""


def propose(run):
    info = settings(bondscope.ROOT, run.case_id)
    if info['locked'] or len(info['tables']) < 2 or info['configuration']:
        return None
    roles = {m['view']: m['role'] for m in case_metadata(bondscope.ROOT, run.case_id).get('materials', [])}
    passages = [{'file': file, 'line': i, 'quote': line}
                for file, raw in run.raw.items()
                if Path(file).suffix.lower() in ('.md', '.txt')
                and (roles.get(file) in ('brief', 'dictionary') or Path(file).stem.lower() in ('brief', 'data_dictionary'))
                for i, line in enumerate(raw.decode('utf-8-sig').splitlines(), 1)
                if 0 < len(line) < 1500]
    schemas = {t['file']: t['columns'] for t in info['tables']}
    refs = []

    def lines(pattern):
        return [r for r in passages if re.search(pattern, r['quote'], re.I)]

    # Bind a rule to its own sentence, but cite the original numbered line.
    # Splitting on a bare dot would also truncate CSV names and decimals.
    clauses = [(ref, sentence) for ref in passages
               for sentence in re.split(r'(?<=[.!?;])\s+', ref['quote'])]

    def matching(pattern):
        return [(ref, sentence) for ref, sentence in clauses if re.search(pattern, sentence, re.I)]

    def single(items):
        if not items:
            raise MissingRule('No matching declaration')
        if any(x != items[0] for x in items):
            raise ValueError('Conflicting declarations')
        return items[0]

    def columns(line, table):
        return [c for c in re.findall(r'\w+', line) if c in schemas[table]]

    def listed(pattern, table):
        found = [(ref, columns(sentence, table)) for ref, sentence in matching(pattern)]
        return [(r, cols) for r, cols in found if cols]

    if veto(passages):
        return None

    def explicit_rule():
        authority = [(r, n) for r, sentence in matching(r'(?:подтверждающ\w*|первичн\w*) источник|authoritative source')
                     for n in schemas if n in sentence and not re.search(r'\bне\b.{0,25}источник', sentence, re.I)]
        source = single([n for _, n in authority])
        candidates = [n for n in schemas if n != source]
        if len(candidates) > 1:
            declarations = matching(r'(?:полный ключ|full key)[^.]*:')
            keys_mentioned = {c for _, sentence in declarations for n in candidates
                              for c in columns(sentence, n)}
            if not keys_mentioned:
                raise MissingRule('No explicit target key')
            candidates = [n for n in candidates if keys_mentioned.issubset(schemas[n])]
        target = single(candidates)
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
        for ref, sentence in matching(r'(?:заполн\w*|перенос\w*).{0,30}пуст\w*|fill.{0,20}empty'):
            left = [c for c in columns(sentence, target) if c not in keys]
            right = [c for c in columns(sentence, source) if c not in [p['source'] for p in pairs]]
            if len(set(left)) == len(set(right)) == 1 and not re.search(r'нельзя|запрещ|не разреш|forbidden', sentence, re.I):
                transfers.append((ref, (left[0], right[0])))
        target_value, source_value = single([pair for _, pair in transfers])
        refs.append(transfers[0][0])
        return source, target, pairs, target_value, source_value

    try:
        hypothesis = False
        try:
            source,target,pairs,target_value,source_value = explicit_rule()
        except MissingRule:
            source,target,keys,target_value,source_value,refs,hypothesis = shared_rule(passages,schemas,single)
            pairs = [dict(target=k,source=k) for k in keys]
            transfers = lines(r'заполнить пустое|можно перенести|fill (?:the )?empty')
            if not transfers and not hypothesis:
                return None
            refs.extend(transfers)
        keys = [p['target'] for p in pairs]
        trims = [(r, k) for r, sentence in matching(r'(?:разреш|можно|allowed).{0,70}(?:внешние пробелы|trim)')
                 for k in columns(sentence, target) if k in keys and target in sentence]
        for ref in lines(r'(?:пробелы.*незначим|whitespace.*insignificant)'):
            for phrase in reversed(re.split(r'\.\s+',ref['quote'].split('пробелы')[0])):
                candidates = set(keys) & set(columns(phrase,target))
                if candidates:
                    if len(candidates) == 1:
                        trims.append((ref, next(iter(candidates))))
                    break
        trim = single([k for _, k in trims]) if trims else None
        if trims:
            refs.append(trims[0][0])
        identifiers = [(r, c) for r, sentence in matching(r'уникальн\w*|unique') for c in columns(sentence, source)
                       if c.lower().endswith('_id') and c not in [p['source'] for p in pairs]]
        source_id = single([c for _, c in identifiers]) if identifiers else None
        if identifiers:
            refs.append(identifiers[0][0])
        sets = []
        for ref, sentence in matching(r'допустим|allowed values'):
            m = re.search(r'(?:допустим\w* (?:ровно )?(?:строковые )?(?:значения|статус(?:ы)?)|allowed values)\s*:?\s*'
                          r'([a-z0-9_-]+(?:(?:,\s*| (?:либо|или|и|or) )[a-z0-9_-]+)+)(?=[.;]|$)', sentence, re.I)
            if m:
                sets.append((ref, re.split(r',\s*| (?:либо|или|и|or) ', m.group(1))))
        if not sets:
            for ref in passages:
                if re.search(r'\b'+re.escape(target_value)+r'\s*[—:=]\s*0,\s*1\s+или пуст', ref['quote']):
                    sets.append((ref,['0','1']))
        if sets:
            allowed = single([v for _, v in sets])
            refs.append(sets[0][0])
        elif (source_value,target_value)==('trade_price','last_trade_price') and lines(r'цены .*процент'):
            allowed = None
            refs.append(lines(r'цены .*процент')[0])
        else:
            return None
        data = dict(case_id=run.case_id, source=source, target=target, key_pairs=pairs,
                    source_id=source_id, target_value=target_value, source_value=source_value,
                    allowed_values=allowed, trim_column=trim, source_hashes={n:info['source_hashes'][n] for n in (source,target)},
                    base_revision=info['base_revision'],
                    authority_note=f"{refs[0]['file']}:{refs[0]['line']} — {next((s for r,s in clauses if r == refs[0] and source in s), refs[0]['quote'])}")
        result = preview(bondscope.ROOT, data)
        if result['warnings']:
            return None
        result['hypothesis'] = hypothesis
        result['evidence'] = list({(r['file'], r['line']): r for r in refs}.values())
        run.check_sources()
        return result
    except ValueError:
        # Missing, conflicting or invalid declarations never turn into permissions.
        return None
