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
