"""Factual report payload assembled without a language model or source rewriting."""
import copy

from evidence_audit import seal_references


def report_snapshot(result, run):
    if result.get('case_id') != run.case_id or result.get('run_id') != run.run_id:
        raise ValueError('Report belongs to a different run')
    run.check_sources()
    outcome = result['outcome']
    checks = seal_references(outcome['document_checks'], run)
    if any(c.get('semantic_status') not in ('model_reviewed', 'unresolved') for c in checks):
        raise ValueError('Report requires explicit grounding status for every finding')
    fields = ('requirement', 'status', 'analysis', 'action', 'question', 'proposed_wording',
              'target_file', 'evidence', 'semantic_status', 'proposal_warning', 'citation_validation')
    return {'case_id': run.case_id, 'run_id': run.run_id, 'status': outcome['status'],
            'publication_ready': False, 'automatically_applied': False,
            'coverage': copy.deepcopy(outcome['coverage']),
            'findings': [{k: copy.deepcopy(c[k]) for k in fields if k in c} for c in checks],
            'limitations': list(outcome.get('limitations', [])),
            'model_policy': copy.deepcopy(result.get('model_policy', {})),
            'generation': 'deterministic_snapshot'}
