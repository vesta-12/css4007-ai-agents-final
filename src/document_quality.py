"""Production document route: one analysis, focused grounding, bounded correction."""
import copy

from document_review import collect_sources
from document_review_direct import review_documents_direct
from evidence_audit import seal_references, audit_checks, correct_checks, apply_audit
from model_config import task_model


def verify_result(client, result, run, on_event=None):
    passages, coverage = collect_sources(run)
    result = copy.deepcopy(result)
    outcome = result['outcome']
    original = seal_references(outcome['document_checks'], run)
    current = copy.deepcopy(original)
    audits, calls, failure = [], 0, None
    decisions = []
    phase = 'verification'

    def emit(stage):
        if on_event:
            on_event({'stage': stage, 'revision': run.revision})

    try:
        if current:
            emit('verifying')
            calls += 1
            decisions, _ = audit_checks(client, current, passages, coverage=coverage)
            audits.append({'stage': 'verification', 'decisions': copy.deepcopy(decisions)})
            flagged = [i for i, d in enumerate(decisions) if d['analysis_verdict'] == 'revise'][:8]
            if flagged:
                phase = 'correction'
                emit('correcting_analysis')
                calls += 1
                corrected, _ = correct_checks(client, [current[i] for i in flagged], [decisions[i] for i in flagged], passages, run)
                corrected = seal_references(corrected, run)
                phase = 'correction_verification'
                emit('verifying')
                calls += 1
                checked, _ = audit_checks(client, corrected, passages, coverage=coverage)
                audits.append({'stage': 'correction_verification', 'original_indexes': flagged, 'decisions': copy.deepcopy(checked)})
                for index, c, d in zip(flagged, corrected, checked):
                    current[index], decisions[index] = c, dict(d, index=index)
    except Exception as exc:
        # Provider refusal, invalid audit or context overflow cannot count as success.
        # Keep candidate evidence available, withhold unverified assertions.
        failure = type(exc).__name__
        # A later correction failure does not invalidate independent decisions
        # already checked against the original sources. Corrected candidates are
        # only adopted after their own audit succeeds.
        accepted = {d['index']: d for d in decisions if d['analysis_verdict'] == 'supported'}
        decisions = [accepted.get(i) or {'index': i, 'analysis_verdict': 'needs_context', 'action_ok': False, 'wording_ok': False,
                      'reason': 'Перепроверка не завершена (' + failure + ').', 'evidence': c['evidence'],
                      'model': task_model('verification')} for i, c in enumerate(current)]
    checked = seal_references(apply_audit(current, decisions), run)
    unresolved = sum(c.get('semantic_status') == 'unresolved' for c in checked)
    outcome.update(document_checks=checked, candidate_checks=original, grounding_audits=audits,
                   scope='source_grounded_document_review', publication_ready=False, export_eligible=False,
                   issue_count=sum(c['status'] != 'supported' for c in checked),
                   supported_count=sum(c['status'] == 'supported' for c in checked),
                   unresolved_count=unresolved, verification_error=failure,
                   verification_error_stage=phase if failure else None)
    incomplete = unresolved or failure or not checked or any(v != 'read' for v in outcome['coverage'].values())
    outcome['status'] = 'partial' if incomplete else 'needs_input' if outcome['issue_count'] else 'checked'
    outcome['limitations'] = [
        'Цитаты сверены с текстом и хешем источника. Модельную перепроверку прошли ' + str(len(checked) - unresolved) + ' из ' + str(len(checked)) + ' выводов. Это не гарантия полноты или истинности.',
        'Неподтверждённые выводы отмечены отдельно. Изменения условий требуют решения организатора; исходники не изменены.',
        'Один цикл исправления, не более восьми спорных выводов. Незавершённая перепроверка не означает отсутствие проблем.',
    ]
    outcome.setdefault('review_stages', []).append({'id': 'grounding', 'state': 'partial' if incomplete else 'completed',
        'title': 'Проверка выводов и цитат', 'candidate_ids': list(range(len(checked)))})
    result.update(strategy='analysis_then_grounding', model_calls=result.get('model_calls', 0) + calls,
                  model_policy={'analysis': result.get('model'), 'verification': task_model('verification'),
                                'correction': task_model('correction'), 'max_correction_rounds': 1},
                  stop_reason='verification_incomplete' if incomplete else 'model_finished')
    run.check_sources()
    return result


def review_documents_quality(client, model, run, on_event=None):
    # Initial full reading uses the evaluated single-pass prompt; avoid injecting
    # calculation instructions that reduced recall in development experiments.
    def progress(event):
        if on_event and event['stage'] != 'finished':
            on_event(event)
    result = review_documents_direct(client, model, run, progress)
    result = verify_result(client, result, run, on_event)
    if on_event:
        on_event({'stage': 'finished', 'revision': run.revision})
    return result

def recheck_unresolved(client, previous, run, on_event=None):
    """Re-audit only pending candidates of this exact material version."""
    from case_tools import fingerprint
    hashes = {name: fingerprint(data) for name, data in run.raw.items()}
    if (previous.get('case_id') != run.case_id or previous.get('source_hashes') != hashes
            or previous.get('mode') != 'documents' or previous.get('state') != 'finished'):
        raise ValueError('Предыдущая проверка не соответствует загруженной версии.')
    result = copy.deepcopy(previous['result'])
    outcome = result['outcome']
    checks = seal_references(outcome['document_checks'], run)
    pending = [i for i, c in enumerate(checks) if c.get('semantic_status') == 'unresolved']
    if not pending or result.get('strategy') not in ('analysis_then_grounding', 'focused_recheck'):
        raise ValueError('Нет подходящих выводов для перепроверки.')
    candidates = []
    for i in pending:
        check = copy.deepcopy(checks[i])
        check.update(check.pop('unverified_candidate'))
        check.pop('semantic_status')
        check.pop('semantic_review')
        candidates.append(check)
    passages, coverage = collect_sources(run)
    result.update(run_id=run.run_id, previous_run_id=previous['run_id'], model_calls=1,
                  strategy='focused_recheck', rechecked_indexes=pending)
    if on_event:
        on_event({'stage': 'verifying', 'revision': 0, 'indexes': pending})
    try:
        decisions, _ = audit_checks(client, candidates, passages, coverage=coverage)
        replacements = seal_references(apply_audit(candidates, decisions), run)
        for index, replacement in zip(pending, replacements):
            replacement['semantic_review']['index'] = index
            checks[index] = replacement
        outcome['grounding_audits'] = [{'stage': 'focused_recheck', 'original_indexes': pending, 'decisions': decisions}]
        outcome.update(verification_error=None, verification_error_stage=None)
    except Exception as exc:
        # Do not discard previously checked findings on a temporary provider failure.
        outcome.update(verification_error=type(exc).__name__, verification_error_stage='focused_recheck')
        outcome['grounding_audits'] = []
    unresolved = sum(c.get('semantic_status') != 'model_reviewed' for c in checks)
    issues = sum(c['status'] != 'supported' for c in checks)
    partial = unresolved or any(v != 'read' for v in coverage.values())
    outcome.update(document_checks=checks, issue_count=issues, supported_count=len(checks)-issues,
                   unresolved_count=unresolved, coverage=coverage,
                   status='partial' if partial else 'needs_input' if issues else 'checked')
    outcome['limitations'] = [
        f'Повторно проверено выводов: {len(pending)}. Остальные заимствованы из предыдущей проверки той же версии.',
        f'Из {len(checks)} выводов требуют уточнения: {unresolved}. Предложения не изменяют исходники.']
    outcome['review_stages'] = [{'id':'focused_recheck', 'title':'Проверка спорных выводов',
                                 'state':'partial' if partial else 'completed', 'candidate_ids':pending}]
    result['stop_reason'] = 'verification_incomplete' if partial else 'model_finished'
    run.check_sources()
    if on_event:
        on_event({'stage': 'finished', 'revision': 0})
    return result
