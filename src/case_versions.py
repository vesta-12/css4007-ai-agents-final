"""Create a linked, read-only recheck from the same bytes as the organizer's ZIP."""
import base64
import shutil

import bondscope
from case_ingest import case_metadata, import_case
from case_package import participant_files, prepare_materials
from case_tools import CaseRun
from reconciliation_config import canonical, digest, fixed_profile, preview, save, settings


def revisions(root, parent):
    for folder in (root / 'cases').glob('upload_*'):
        if not folder.is_dir() or folder.is_symlink():
            continue
        meta = case_metadata(root, folder.name)
        if meta.get('revision', {}).get('parent') == parent:
            yield meta


def copy_rules(root, original, child_id):
    if not original.profile or original.profile.get('origin') != 'organizer':
        return
    # Carry over only the existing organizer-owned mapping. Never infer authority
    # from a role or a file, and validate both changed CSV versions again.
    config = settings(root, original.case_id)
    if config['status'] != 'active':
        raise ValueError('Правила сверки изменились. Откройте кейс заново.')
    rule = config['configuration']
    tables = settings(root, child_id)
    hashes = {rule[k]: tables['source_hashes'][rule[k]] for k in ('source', 'target')}
    checked = preview(root, dict(rule, case_id=child_id, base_revision=None, source_hashes=hashes))
    save(root, dict(configuration=checked['configuration'], preview_id=checked['preview_id'],
                    confirmed_authority=True))


def recheck(flows, name, case_id, token, approve_drafts, text_ids=None):
    """Do not make a second paid request for an identical copy, even after restart."""
    service, root = flows.reviews, bondscope.ROOT
    with service.lock:
        service.check_owner(None)
        if any(j['state'] == 'running' for j in service.jobs.values()):
            raise ValueError('Дождитесь завершения текущей проверки.')
        original, overview, offer, files, selected = prepare_materials(
            service, case_id, token, approve_drafts, text_ids)
        if not selected and not offer['drafts']:
            raise ValueError('Нет выбранных исправлений. Проверьте исходные материалы.')
        meta = case_metadata(root, case_id)
        hashes = {n: digest(raw) for n, raw in files.items()}
        version = digest(canonical(hashes))
        signature = digest(canonical([case_id, version, original.profile]))
        for existing in revisions(root, case_id):
            if existing['revision']['signature'] != signature:
                continue
            candidate = CaseRun(existing['id'])
            if candidate.profile == original.profile and participant_files(candidate) == files:
                return {'id': existing['id'], 'reused': True}
        base = meta.get('revision', {}).get('base', name)
        copy_name = base[:81] + ' · ' + version[:8].upper()
        lineage = dict(parent=case_id, base=base, signature=signature, version=version,
                       fixed_profile=fixed_profile(root, case_id),
                       edits=len(selected) + len(offer['changes']), count_basis='grouped_v1',
                       previous_count=sum(overview['counts'][k] for k in ('problems', 'missing_inputs', 'questions'))
                       if overview['counts_complete'] else None)
        roles = {m['original']: m['role'] for m in meta.get('materials', [])}
        defaults = {'brief.md': 'brief', 'rubric.md': 'rubric', 'data_dictionary.md': 'dictionary'}
        items = [{'name': n, 'role': roles.get(n, defaults.get(n, 'data' if n.lower().endswith('.csv') else 'attachment')),
                  'content': base64.b64encode(raw).decode()} for n, raw in files.items()]
        child = import_case(root, {'name': copy_name, 'files': items}, revision=lineage)['id']
        try:
            copy_rules(root, original, child)
            clone = CaseRun(child)
            if clone.profile != original.profile or participant_files(clone) != files:
                raise ValueError('Не удалось подтвердить содержимое копии.')
            original.check_sources()
        except Exception:
            # Only roll back this newly created, never launched local copy.
            (root / '.private/reconciliation' / (child + '.json')).unlink(missing_ok=True)
            shutil.rmtree(root / 'cases' / child)
            shutil.rmtree(root / '.private/uploads' / child)
            raise
        flows.start(child, allow_repairs=False)
        return {'id': child, 'reused': False}
