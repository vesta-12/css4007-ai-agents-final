"""Combine independent review results without inventing findings or readiness."""
from finding_groups import group_findings
from review_result import DATA_ERRORS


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
        if state != 'stale' and record.get('error') == 'balance_exhausted':
            reviews[-1]['balance_exhausted'] = True
        if state != 'finished' or outcome.get('status') == 'failed': continue
        # A partial document review still has actionable candidates. Withhold
        # unverified assertions, not the existence of the pending review work.
        if mode != 'documents' and outcome.get('status') == 'partial': continue
        if mode == 'documents':
            for index, check in enumerate(outcome.get('document_checks', [])):
                pending = check.get('semantic_status') != 'model_reviewed'
                if check['status'] == 'supported' and not pending: continue
                group = 'questions' if pending else {'contradiction': 'problems', 'missing_input': 'missing_inputs'}.get(check['status'], 'questions')
                findings.append({'group': group, 'title': 'Вывод требует ручной проверки' if pending else check['requirement'],
                                 'text': 'Соответствие вывода источникам не подтверждено. Сверьте приведённые строки.' if pending else check['analysis'],
                                 'verification_pending': pending, 'provisional': outcome.get('status') == 'partial',
                                 'action': 'Проверьте основание вывода или повторите анализ.' if pending else check.get('action', ''), 'run_id': record['run_id'], 'mode': mode, 'index': index,
                                 'evidence': check.get('evidence', [])})
            if any(c.get('semantic_status') != 'model_reviewed' for c in outcome.get('document_checks', [])):
                reviews[-1]['status'] = 'partial'
        elif mode == 'spread':
            if outcome.get('report_status') != 'no_issue':
                group = 'missing_inputs' if outcome.get('report_status') == 'confirmed' else 'questions'
                findings.append({'group': group, 'title': 'Выполнимость расчёта спреда', 'text': outcome.get('finding', ''),
                    'action': outcome.get('next_action', ''), 'run_id': record['run_id'], 'mode': mode, 'index': 0, 'evidence': outcome.get('evidence', [])})
        else:
            counts['draft_cells'] += outcome.get('changed_cells', 0)
            counts['approved_drafts'] += sum(d.get('decision') == 'approved' for d in record.get('decisions', {}).values())
            recommendations = outcome.get('recommendations', [])
            counts['questions'] += max(0, (outcome.get('unresolved_count', 0) or 0) - len(recommendations))
            for index, item in enumerate(recommendations):
                reason = item.get('reason', '')
                group = ('problems' if reason in DATA_ERRORS else
                         'missing_inputs' if reason in ('missing_or_ambiguous_confirmation', 'incomplete_target_key', 'unconfirmed_existing_value') else 'questions')
                findings.append({'group': group, 'title': item.get('title', 'Запись требует проверки'),
                                 'text': item.get('action', ''), 'action': '', 'run_id': record['run_id'], 'mode': mode,
                                 'index': index, 'evidence': item.get('evidence', [])})
    findings = group_findings(findings, latest)
    pending_review_count = sum(f.get('verification_pending', False) for f in findings)
    for finding in findings:
        counts[finding['group']] += 1
    unmapped = capabilities.get('can_configure') and not capabilities['tables']
    # Empty paired tables already produce a specific finding during reconciliation.
    blocked = unmapped or any(p['state'] == 'invalid' or (p['state'] == 'empty' and not p['paired'])
                              for p in capabilities.get('csv_profiles', []))
    status = 'running' if any(r['state'] == 'running' for r in reviews) else (
        'not_started' if all(r['state'] == 'not_started' for r in reviews) else
        'partial' if blocked or any(r['state'] != 'finished' or r.get('status') in ('partial', 'failed') for r in reviews) else
        'needs_attention' if counts['problems'] + counts['questions'] + counts['missing_inputs'] else 'reviewed')
    history = [{'run_id': r['run_id'], 'mode': r['mode'], 'created_at': r.get('created_at'), 'state': r['state'],
                'sources_current': r.get('sources_current', False), 'archived': r.get('archived', False)}
               for r in sorted(records, key=lambda r: r.get('created_at', 0), reverse=True)]
    complete = not blocked and all(r['state'] == 'finished' and r.get('status') not in ('partial', 'failed', None) for r in reviews)
    metrics = {}
    for key, value in counts.items():
        relevant = [r for r in reviews if r['mode'] == 'tables'] if key in ('draft_cells', 'approved_drafts') else reviews
        ready = not blocked and all(r['state'] == 'finished' and r.get('status') not in ('partial', 'failed', None) for r in relevant)
        metric_state = 'not_applicable' if not relevant else 'complete' if ready else 'incomplete'
        metrics[key] = {'value': value if relevant and (ready or value > 0) else None, 'state': metric_state}
    exhausted = any(r.get('balance_exhausted') for r in reviews)
    return {'case_id': case_id, 'status': status, 'counts': counts, 'balance_exhausted': exhausted, 'reviews': reviews, 'findings': findings,
            'metrics': metrics, 'counts_complete': complete, 'pending_review_count': pending_review_count,
            'history': history, 'publication_ready': False, 'capabilities': capabilities,
            'notes': (['Проверка остановлена: исчерпан баланс или лимит расходов API.'] if exhausted else []) +
                     ['Счётчики относятся к последним актуальным запускам. Неподтверждённые выводы учтены как вопросы для проверки, а не установленные проблемы.',
                      'Прочерк означает, что результат ещё не установлен или показатель неприменим. При неполной проверке числа отражают только уже найденные замечания.',
                      'Повторы одной проблемы учтены один раз. У каждого замечания сохранены исходные строки и проверки.',
                      'Изменения ячеек относятся к черновикам: исходные файлы не перезаписывались.']}
