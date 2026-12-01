"""Combine independent review results without inventing findings or readiness."""
def build_overview(case_id, records, capabilities):
    modes = ['documents'] + (['tables'] if capabilities['tables'] or any(r['mode'] == 'tables' for r in records) else []) + (['spread'] if capabilities.get('spread') else [])
    latest = {}
    for record in sorted(records, key=lambda r: r.get('created_at', 0)):
        latest[record['mode']] = record
    counts = dict(problems=0, questions=0, missing_inputs=0, draft_cells=0, approved_drafts=0)
    findings, reviews = [], []
    for mode in modes:
        record = latest.get(mode)
        if not record:
            reviews.append({'mode': mode, 'state': 'not_started', 'run_id': None})
            continue
        result = record.get('result') or {}
        outcome = result.get('outcome') or {}
        state = 'stale' if not record.get('sources_current', False) else record['state']
        reviews.append({'mode': mode, 'run_id': record['run_id'], 'state': state, 'status': outcome.get('status'),
                        'created_at': record.get('created_at'), 'archived': record.get('archived', False), 'model': result.get('model')})
        if state != 'finished' or outcome.get('status') in ('partial', 'failed'): continue
        if mode == 'documents':
            for index, check in enumerate(outcome.get('document_checks', [])):
                if check['status'] == 'supported': continue
                group = 'questions' if check.get('semantic_status') == 'unresolved' else {'contradiction': 'problems', 'missing_input': 'missing_inputs'}.get(check['status'], 'questions')
                counts[group] += 1
                findings.append({'group': group, 'title': check['requirement'], 'text': check['analysis'],
                                 'action': check.get('action', ''), 'run_id': record['run_id'], 'mode': mode, 'index': index,
                                 'evidence': check.get('evidence', [])})
        elif mode == 'spread':
            if outcome.get('report_status') != 'no_issue':
                group = 'missing_inputs' if outcome.get('report_status') == 'confirmed' else 'questions'
                counts[group] += 1
                findings.append({'group': group, 'title': 'Выполнимость расчёта спреда', 'text': outcome.get('finding', ''),
                    'action': outcome.get('next_action', ''), 'run_id': record['run_id'], 'mode': mode, 'index': 0, 'evidence': outcome.get('evidence', [])})
        else:
            counts['draft_cells'] += outcome.get('changed_cells', 0)
            counts['approved_drafts'] += sum(d.get('decision') == 'approved' for d in record.get('decisions', {}).values())
            recommendations = outcome.get('recommendations', [])
            counts['questions'] += max(0, (outcome.get('unresolved_count', 0) or 0) - len(recommendations))
            for index, item in enumerate(recommendations):
                reason = item.get('reason', '')
                group = ('problems' if reason in ('conflicting_existing_value', 'conflicting_existing_price', 'invalid_source_value') else
                         'missing_inputs' if reason in ('missing_or_ambiguous_confirmation', 'incomplete_target_key', 'unconfirmed_existing_value') else 'questions')
                counts[group] += 1
                findings.append({'group': group, 'title': item.get('title', 'Запись требует проверки'),
                                 'text': item.get('action', ''), 'action': '', 'run_id': record['run_id'], 'mode': mode,
                                 'index': index, 'evidence': item.get('evidence', [])})
    status = 'running' if any(r['state'] == 'running' for r in reviews) else (
        'not_started' if all(r['state'] == 'not_started' for r in reviews) else
        'partial' if any(r['state'] != 'finished' or r.get('status') in ('partial', 'failed') for r in reviews) else
        'needs_attention' if counts['problems'] + counts['questions'] + counts['missing_inputs'] else 'reviewed')
    history = [{'run_id': r['run_id'], 'mode': r['mode'], 'created_at': r.get('created_at'), 'state': r['state'],
                'sources_current': r.get('sources_current', False), 'archived': r.get('archived', False)}
               for r in sorted(records, key=lambda r: r.get('created_at', 0), reverse=True)]
    return {'case_id': case_id, 'status': status, 'counts': counts, 'reviews': reviews, 'findings': findings,
            'history': history, 'publication_ready': False, 'capabilities': capabilities,
            'notes': ['Счётчики относятся к последним актуальным запускам. Замечания разных проверок не объединяются автоматически.',
                      'Изменения ячеек относятся к черновикам: исходные файлы не перезаписывались.']}
