"""Export exactly the revisions displayed to the organizer, never internal run files."""
import io
import json
from pathlib import Path
from html import escape
from document_patches import suggestions, apply_selected
import zipfile

import bondscope
from case_ingest import case_metadata, SCOPE_NAME
from case_report import render_html
from case_tools import CaseRun, fingerprint
from reconciliation_config import canonical, digest, POLICY_FILE


def offer(service, snapshot, overview):
    drafts, changes, texts = [], [], []
    for review in overview['reviews']:
        if review['mode'] == 'documents' and review['state'] == 'finished':
            texts = suggestions(snapshot, service.get(review['run_id']))
        if review['mode'] != 'tables' or review['state'] != 'finished':
            continue
        job = service.get(review['run_id'])
        outcome = (job['result'] or {}).get('outcome', {})
        if not job['sources_current'] or not outcome.get('export_eligible'):
            continue
        for draft in outcome['drafts']:
            decision = job['decisions'].get(draft['draft_id'], {}).get('decision')
            if decision == 'rejected':
                continue
            drafts.append(dict(run_id=job['run_id'], draft_id=draft['draft_id'], file=draft['file'],
                               sha256=draft['sha256'], approved=decision == 'approved'))
            changes.extend(c for c in outcome['changes'] if c['file'] == draft['file'])
    token = digest(canonical([snapshot.case_id, snapshot.profile, {n:fingerprint(v) for n,v in snapshot.raw.items()},
                              [(r['run_id'], r['state'], r.get('status')) for r in overview['reviews']], drafts, texts]))
    return {'token': token, 'drafts': drafts, 'changes': changes, 'text_groups': texts}


def participant_files(snapshot):
    meta = case_metadata(bondscope.ROOT, snapshot.case_id)
    if not snapshot.case_id.startswith('upload_'):
        return {n:v for n,v in snapshot.raw.items() if n not in (POLICY_FILE, SCOPE_NAME)}
    if not meta or set(m['view'] for m in meta['materials']) != set(snapshot.raw) - {SCOPE_NAME, POLICY_FILE}:
        raise ValueError('Не удалось сверить список оригиналов.')
    result = {}
    for m in meta['materials']:
        name = m['original']
        path = bondscope.ROOT / '.private/uploads' / snapshot.case_id / 'originals' / name
        if Path(name).name != name or '\\' in name or ':' in name or not name or path.resolve() != path:
            raise ValueError('Недопустимое имя оригинала.')
        raw = path.read_bytes()
        if fingerprint(raw) != m['original_sha256'] or fingerprint(snapshot.raw[m['view']]) != m['view_sha256']:
            raise ValueError('Оригинал изменился. Загрузите его и повторите проверку.')
        result[name] = raw
    return result


def package(service, case_id, name, token, approve_drafts, text_ids=None):
    with service.lock:
        service.check_owner(None)
        run = CaseRun(case_id)
        overview = service.overview(case_id)
        if overview['status'] in ('not_started', 'running') or not any(r['state'] == 'finished' for r in overview['reviews']):
            raise ValueError('Сначала завершите проверку.')
        proposed = offer(service, run, overview)
        if token != proposed['token']:
            raise ValueError('Состав комплекта изменился. Обновите страницу.')
        materials = participant_files(run)
        selected = apply_selected(materials, proposed['text_groups'], [] if text_ids is None else text_ids)
        if type(approve_drafts) is not bool or bool(proposed['drafts']) != approve_drafts:
            raise ValueError('Подтвердите именно эти исправления.')
        for draft in proposed['drafts']:
            job = service.jobs.get(draft['run_id']) or service.restored_job(draft['run_id'])
            service.verified_bytes(job, draft['draft_id'], draft['sha256'])
        for draft in proposed['drafts']:
            args = {k:draft[k] for k in ('run_id', 'draft_id', 'sha256')}
            if not draft['approved']:
                service.decide(**args, decision='approved')
            draft["approved"] = True
            _, materials[draft['file']] = service.export(**args)
        report = service.validated_report(case_id, name)
        unchecked = (sum(n.lower().endswith('.csv') for n in materials) >= 2
                     and not overview['capabilities']['tables'])
        complete = (report['counts_complete'] and not unchecked and
                    report['counts']['draft_cells'] == len(proposed['changes']))
        stamp = ('НУЖНА ПЕРЕПРОВЕРКА' if selected else 'ПРОВЕРКА НЕПОЛНАЯ' if not complete else
                 'ЕСТЬ ЗАМЕЧАНИЯ' if report['status'] != 'reviewed' else 'ПРОВЕРЕНО')
        seal = digest(canonical({n:fingerprint(raw) for n,raw in materials.items()}))
        imprint = ('<div style="display:inline-block;border:3px double currentColor;border-radius:8px;'
                   'padding:8px 14px;transform:rotate(-3deg);letter-spacing:.08em;text-align:center;'
                   'font:700 12px/1.6 monospace">ОТК.ai · ' + seal[:8].upper() + '<br>' + stamp + '</div>')
        if unchecked:
            imprint += '<p>Сопоставление таблиц не выполнено. Комплект для доработки.</p>'
        if selected:
            imprint += '<h2>Изменения в копии</h2><p>Выводы и цитаты ниже относятся к исходным документам. Текстовые правки требуют повторного анализа.</p>'
            for change in selected:
                imprint += ('<h3>' + escape(change['file']) + ' · ' + str(change['line']) + '</h3>' +
                            '<p><del>' + escape(change['before']) + '</del></p><p>' + escape(change['after']) + '</p>')
        html = render_html(report).replace('</header>', imprint + '</header>', 1)
        out = io.BytesIO()
        manifest = dict(stamp=stamp, version=seal, publication_ready=False,
                        materials={n:fingerprint(raw) for n,raw in materials.items()},
                        text_changes=selected, drafts=proposed['drafts'], reviews=overview['reviews'])
        with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as archive:
            for filename, raw in materials.items():
                if Path(filename).name != filename or '\\' in filename or ':' in filename:
                    raise ValueError('Недопустимое имя материала.')
                archive.writestr('materials/' + filename, raw)
            archive.writestr('OTK/report.html', html)
            archive.writestr('OTK/manifest.json', json.dumps(manifest, ensure_ascii=False, indent=2))
        run.check_sources()
        return out.getvalue()
