"""Group observations for presentation only. Never renumber or change stored runs."""
import re


def location(ref):
    return ref.get('file'), ref.get('line')


def distinct_refs(refs):
    by_row = {}
    for ref in refs:
        key = location(ref)
        if not key[0] or type(key[1]) is not int or key[1] < 1:
            continue
        if key not in by_row or ('quote' in ref and 'quote' not in by_row[key]):
            by_row[key] = ref
    return list(by_row.values())


def table_refs(item, hashes):
    # Include the affected row, not just the reconciliation policy. Do not
    # copy the whole register row into the overview.
    rows = [item, item.get('source') or {}, *item.get('source_rows', [])]
    return distinct_refs([dict(file=r['file'], line=r['line'], source_sha256=hashes.get(r['file']))
                          for r in rows if r.get('file') and r.get('line')] + item.get('evidence', []))


def normalized(text):
    return ' '.join(text.casefold().replace('ё', 'е').split()).strip(' .!?')


def same_document(a, b):
    """A generic placeholder or a shared paragraph alone does not identify a problem."""
    if a['status'] != b['status'] or a.get('semantic_status') != b.get('semantic_status'):
        return False
    left, right = (set(map(location, c.get('evidence', []))) for c in (a, b))
    if not left.intersection(right):
        return False
    if any(a.get(k) != b.get(k) for k in ('target_file', 'proposed_wording', 'missing_materials')):
        return False
    title, text = (bool(a.get(k)) and normalized(a[k]) == normalized(b.get(k, ''))
                   for k in ('requirement', 'analysis'))
    if a.get('semantic_status') != 'model_reviewed':
        return title and text and left == right
    if text and (title or left == right):
        return True
    if left != right:
        return False
    if title and a.get('action') and a.get('action') == b.get('action') and a.get('question') == b.get('question'):
        return True
    # An identical pair of cited deadline clauses may be described in different words.
    return (len(left) >= 2 and all(re.search(r'дедлайн|срок сдачи|deadline', normalized(c['requirement']))
                                  for c in (a, b))
            and sum(bool(re.search(r'\b\d{1,2}:\d{2}\b', ref.get('quote', ''))) for ref in a['evidence']) >= 2)


def table_identity(item):
    reason = item.get('reason')
    if not reason or not item.get('file') or not item.get('line'):
        return None
    key = item.get('key')
    if reason in ('duplicate_source_key', 'duplicate_target_key') and key and all(str(v).strip() for v in key.values()):
        return reason, item['file'], tuple(sorted(key.items()))
    if reason in ('trim_blocked_by_policy_or_key_ambiguity', 'blocked_by_key_normalization'):
        return 'blocked_normalization', location(item)
    return reason, location(item), item.get('column'), item.get('decision')


def matches_document(check, mode, item):
    """Require a shared affected row AND a matching rule. Never match by title alone."""
    if check.get('semantic_status') != 'model_reviewed':
        return False
    cited = set(map(location, check.get('evidence', [])))
    text = normalized(check['requirement'] + ' ' + check['analysis'])
    if mode == 'spread':
        return (item.get('report_status') == 'confirmed' and check['status'] in ('missing_input', 'contradiction')
                and re.search(r'\b(?:спред\w*|spread)\b', text)
                and re.search(r'отсутств|невозмож|нет |не хватает|недостаточ|missing|unavailable|cannot', text)
                and any(ref.get('file') == 'rubric.md' and location(ref) in cited
                        and re.search(r'спред|spread', ref.get('quote', ''), re.I)
                        for ref in item.get('evidence', [])))
    reason = item.get('reason')
    row = (item.get('source') or {}) if reason == 'invalid_source_value' else item
    if reason == 'ambiguous_source_key':
        rows = item.get('source_rows', [])
        if len(rows) < 2 or not all(location(r) in cited for r in rows):
            return False
    elif location(row) not in cited:
        return False
    if reason in ('duplicate_source_key', 'duplicate_target_key', 'ambiguous_source_key'):
        keys = item.get('key', {})
        return (check['status'] == 'contradiction' and keys and
                all(mentions(text, field) for field in keys) and
                re.search(r'уникальн|дубликат|повтор|duplicate|unique', text))
    if check['status'] not in ('contradiction', 'missing_input'):
        return False
    if reason == 'empty_table':
        return re.search(r'только заголов|нет записей|нет строк|header.only|empty table', text)
    if not mentions(text, row.get('column')):
        return False
    if reason == 'invalid_date':
        return re.search(r'календар|некорректн\w* дат|неверн\w* дат|несуществующ\w* дат|invalid date|calendar', text)
    if reason in ('invalid_source_value', 'invalid_source_field', 'invalid_target_value'):
        return re.search(r'диапазон|домен|допустим|вне интервал|out of range|allowed values|domain', text)
    if reason in ('conflicting_existing_value', 'conflicting_existing_price'):
        return (location(item.get('source') or {}) in cited
                and re.search(r'расходят|не совпада|расхождени|различают|mismatch|disagree', text))
    if reason == 'incomplete_target_key':
        return re.search(r'неполн\w* ключ|отсутств|пропущ|пуст\w* пол|incomplete key|missing', text)
    return False


def mentions(text, column):
    return column and re.search(r'(?<!\w)' + re.escape(normalized(column)) + r'(?!\w)', text)


def group_findings(findings, latest):
    """Compare with the original observations, never the union of unrelated citations."""
    groups, table_groups = [], {}
    for f in findings:  # documents precede specialized checks
        mode, index = f['mode'], f['index']
        run = latest[mode]
        outcome = run['result']['outcome']
        member = dict(mode=mode, run_id=f['run_id'], index=index)
        identity = None
        if mode == 'documents':
            item = outcome['document_checks'][index]
        elif mode == 'tables':
            item = outcome['recommendations'][index]
            identity = table_identity(item)
            f['evidence'] = table_refs(item, run.get('source_hashes', {}))
            member.update(file=item.get('file'), line=item.get('line'), column=item.get('column'))
        else:
            item = outcome
        group = table_groups.get(identity)
        if group is None:
            candidates = [g for g, doc in groups if g['mode'] == 'documents' and
                          (same_document(doc, item) if mode == 'documents' else matches_document(doc, mode, item))]
            # A row may support two different rules. Do not arbitrarily pick one.
            if len(candidates) == 1:
                group = candidates[0]
        if group is None:
            group = dict(f, members=[], evidence=distinct_refs(f['evidence']))
            groups.append((group, item))
        else:
            group['evidence'] = distinct_refs(group['evidence'] + f['evidence'])
        group['members'].append(member)
        if identity is not None:
            table_groups[identity] = group
    return [g for g, _ in groups]
