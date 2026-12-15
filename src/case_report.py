from review_result import DATA_ERRORS
"""Portable factual case report. No model calls, network assets or source edits."""
from pathlib import Path
from reconciliation_config import canonical, digest
import copy
import csv
import json
from datetime import datetime, timezone
from html import escape

from archive_replay import restore
from action_plans import grouped_plans, plans_for_record
from case_overview import build_overview
from case_tools import fingerprint
from evidence_audit import seal_references

MODES = {'documents': 'Условия и данные', 'tables': 'Сопоставление таблиц / baseline', 'spread': 'Расчёт спреда'}
STATES = {'not_started': 'Не запускалась', 'running': 'Выполняется', 'failed': 'Запуск остановлен',
          'stale': 'Материалы или правила изменились', 'invalid': 'Результат не прошёл проверку целостности',
          'partial': 'Проверка неполная', 'checked': 'Проверено в указанном объёме',
          'needs_input': 'Нужны решения организатора', 'finished': 'Завершена',
          'needs_attention': 'Нужны решения организатора', 'reviewed': 'Проверки завершены в указанном объёме'}
CHECKS = {'contradiction': 'Противоречие', 'missing_input': 'Недостающие данные', 'ambiguous': 'Неоднозначность',
          'unknown': 'Требуется уточнение', 'supported': 'Требование подтверждено', 'data_issue': 'Проблема в данных', 'confirmed': 'Проблема подтверждена', 'no_issue': 'Противоречие не обнаружено', 'incomplete': 'Проверка неполная'}
DECISIONS = {'approved': 'Принята организатором', 'rejected': 'Отклонена организатором', 'pending': 'Ожидает решения'}


def timestamp(value):
    try:
        return datetime.fromtimestamp(value, timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
    except (ValueError, TypeError, OverflowError, OSError):
        return 'Дата не сохранена'


def consolidate_sections(sections, findings):
    """Fold only after validation. Indices still point to the original run."""
    originals = {(s['run_id'], i): f for s in sections for i, f in enumerate(s['findings'])}
    plans = grouped_plans(findings, [p for s in sections for p in s.get('next_steps', [])])
    folded = set()
    for group in findings:
        members = group['members']
        if len(members) < 2:
            continue
        ids = [(m['run_id'], m['index']) for m in members]
        parts = [originals[key] for key in ids]
        first = parts[0]
        folded.update(ids[1:])
        first['references'] = list(dict.fromkeys(ref for part in parts for ref in part['references']))
        first['checks'] = list(dict.fromkeys(m['mode'] for m in members))
        first['locations'] = list(dict.fromkeys(
            f"{m['file']}:{m['line']}" + (f" · {m['column']}" if m.get('column') else '')
            for m in members if m.get('file')))
        first['impact'] = ' '.join(dict.fromkeys(p['impact'] for p in parts if p.get('impact')))
        first['details'] = [p for p in parts[1:] if p.get('key') and p.get('key') != first.get('key')]
    for section in sections:
        rid = section['run_id']
        section['findings'] = [f for i, f in enumerate(section['findings']) if (rid, i) not in folded]
        section['next_steps'] = [p for p in plans if p['run_id'] == rid]


def assemble(run, name, records, overview):
    """Use latest attempts only; questionable results remain labelled, never replaced by old successes."""
    report = {'case_id': run.case_id, 'name': name, 'generated_at': datetime.now(timezone.utc).isoformat(),
              'sections': [], 'references': [], 'materials': [], 'history': copy.deepcopy(overview['history']),
              'csv_profiles': run.csv_profiles,
              'publication_ready': False, 'model_calls': 0, 'notes': list(overview['notes'])}
    hashes = {n: fingerprint(raw) for n, raw in run.raw.items()}
    for material in run.materials:
        report['materials'].append(dict(material, sha256=hashes[material['file']]))
    # Identify the participant-facing files, not local mapping notes or the
    # extracted text of a Word document. Keep all source hashes for citations.
    from case_ingest import case_metadata, SCOPE_NAME
    from reconciliation_config import POLICY_FILE
    meta = case_metadata(run.folder.parents[1], run.case_id)
    public = {n: h for n, h in hashes.items() if n not in (SCOPE_NAME, POLICY_FILE)}
    originals = meta.get('materials', [])
    if originals and {m['view']: m['view_sha256'] for m in originals} == public:
        public = {m['original']: m['original_sha256'] for m in originals}
    report['source_version'] = digest(canonical(public))
    report['revision'] = meta.get('revision')
    report['unmapped'] = (sum(n.lower().endswith('.csv') for n in hashes) >= 2 and
                          not overview['capabilities'].get('tables'))
    reference_ids = {}

    def cite(ref):
        file, line = ref.get('file'), ref.get('line')
        if file not in run.raw or type(line) is not int or line < 1:
            raise ValueError('Invalid source identity')
        lines = run.raw[file].decode('utf-8-sig').splitlines()
        if line > len(lines) or ('quote' in ref and ref['quote'] != lines[line - 1]):
            raise ValueError('Quote differs from source')
        if ref.get('source_sha256', hashes[file]) != hashes[file]:
            raise ValueError('Source hash differs from reference')
        key = (file, line)
        if key not in reference_ids:
            ref_id = 'source-' + str(len(report['references']) + 1)
            reference_ids[key] = ref_id
            report['references'].append(dict(id=ref_id, file=file, line=line, quote=lines[line-1], sha256=hashes[file]))
        return reference_ids[key]

    def citations(item):
        refs = list(item.get('evidence', []))
        if item.get('source'): refs.append(item['source'])
        refs.extend(item.get('source_rows', []))
        if item.get('file') and item.get('line'): refs.append({'file': item['file'], 'line': item['line']})
        return list(dict.fromkeys(cite(ref) for ref in refs))

    by_id = {r['run_id']: copy.deepcopy(r) for r in records}
    counted = []
    for review in overview['reviews']:
        section = dict(mode=review['mode'], state=review['state'], run_id=review['run_id'],
                       findings=[], changes=[], drafts=[], limitations=[], coverage={}, model=None)
        report['sections'].append(section)
        if not review['run_id']: continue
        record = by_id[review['run_id']]
        result = record.get('result') or {}
        outcome = result.get('outcome') or {}
        section.update(created_at=record.get('created_at'), model=result.get('model'),
                       model_policy=copy.deepcopy(result.get('model_policy', {})))
        counted.append(record)
        if record.get('source_hashes') != hashes:
            record['sources_current'] = False
            section['state'] = 'stale'
        if section['state'] != 'finished': continue
        section['next_steps'] = plans_for_record(record, run)['items']
        section['state'] = outcome.get('status', 'partial')
        section['provisional'] = section['state'] in ('partial', 'failed')
        try:
            if section['mode'] == 'documents':
                for check in outcome.get('document_checks', []):
                    citations(check)
                checks = seal_references(outcome.get('document_checks', []), run)
                record['result']['outcome']['document_checks'] = checks
                for check in checks:
                    refs = citations(check)
                    audited = check.get('semantic_status') == 'model_reviewed'
                    section['findings'].append(dict(
                        title=check['requirement'] if audited else 'Вывод требует ручной проверки',
                        status=check['status'] if audited else 'unknown',
                        text=check['analysis'] if audited else 'Соответствие вывода источникам не подтверждено. Сверьте приведённые цитаты.',
                        action=check.get('action', '') if audited else 'Уточните вывод у автора кейса.',
                        question=check.get('question', '') if audited else '',
                        proposal=check.get('proposed_wording', '') if audited else '',
                        target=check.get('target_file') if audited else None,
                        semantic_status=check.get('semantic_status', 'unresolved'), references=refs))
                    if not audited:
                        record['result']['outcome']['status'] = 'partial'
                        section.update(state='partial', provisional=True)
                section['coverage'] = copy.deepcopy(outcome.get('coverage', {}))
                if not checks or not section['coverage'] or any(v != 'read' for v in section['coverage'].values()):
                    record['result']['outcome']['status'] = 'partial'
                    section.update(state='partial', provisional=True)
            elif section['mode'] == 'tables':
                if section['provisional']:
                    section['limitations'] = ['Незавершённый запуск не подтверждает итоговые исправления. Детали доступны в истории ОТК.']
                    continue
                restored = restore(record, require_export=False)
                outcome = restored['result']['outcome']
                section['baseline'] = copy.deepcopy(outcome.get('baseline'))
                for item in outcome.get('recommendations', []):
                    section['findings'].append(dict(title=item['title'], status=(
                        'data_issue' if item.get('reason') in DATA_ERRORS else
                        'missing_input' if item.get('reason') in ('missing_or_ambiguous_confirmation','incomplete_target_key','unconfirmed_existing_value') else 'ambiguous'), text=item['action'],
                        key=item.get('key'), before=item.get('before'), source_value=item.get('source_value'),
                        action='', question='', proposal='', references=citations(item)))
                for change in outcome['changes']:
                    section['changes'].append(dict(change, references=citations(change)))
                valid_decisions = {}
                for draft in outcome['drafts']:
                    decision = record['decisions'].get(draft['draft_id'], {})
                    state = decision.get('decision', 'pending') if decision.get('sha256') == draft['sha256'] else 'pending'
                    if state not in DECISIONS: state = 'pending'
                    if state != 'pending': valid_decisions[draft['draft_id']] = decision
                    section['drafts'].append({k: draft[k] for k in ('draft_id', 'file', 'sha256', 'revision')})
                    section['drafts'][-1]['decision'] = state
                record['decisions'] = valid_decisions
            else:
                refs = [cite(r) for r in outcome.get('evidence', [])]
                if not refs: raise ValueError('Missing spread evidence')
                section['findings'].append(dict(title='Выполнимость расчёта спреда', status=outcome.get('report_status'),
                    text=outcome.get('finding', ''), impact=outcome.get('impact', ''), action=outcome.get('next_action', ''),
                    question='', proposal='', references=refs))
            section['limitations'] = list(outcome.get('limitations', []))
        except (ValueError, OSError, KeyError, TypeError, IndexError, AttributeError, csv.Error):
            # Never let broken citations or tampered drafts become portable assertions.
            section.update(state='invalid', findings=[], changes=[], drafts=[], coverage={}, baseline=None, next_steps=[],
                           limitations=['Выводы исключены: не удалось подтвердить источники или воспроизвести результат. Повторите проверку в ОТК.'])
            record['state'] = 'failed'
    summary = build_overview(run.case_id, counted, overview['capabilities'])
    consolidate_sections(report['sections'], summary['findings'])
    report.update(status=summary['status'], counts=summary['counts'], metrics=summary['metrics'],
                  counts_complete=summary['counts_complete'], pending_review_count=summary['pending_review_count'], notes=summary['notes'])
    # Invalid sections must not leave orphan citations containing withheld text.
    used = {ref for section in report['sections'] for item in section['findings'] + section['changes'] for ref in item.get('references', [])}
    report['references'] = [r for r in report['references'] if r['id'] in used]
    run.check_sources()
    return report


def report_stamp(report, *, text_changed=False, included_cells=None):
    if text_changed:
        return 'НУЖНА ПЕРЕПРОВЕРКА'
    if (report['unmapped'] or not report['counts_complete'] or
            (included_cells is not None and report['counts']['draft_cells'] != included_cells)):
        return 'ПРОВЕРКА НЕПОЛНАЯ'
    if report['status'] != 'reviewed':
        return 'ЕСТЬ ЗАМЕЧАНИЯ'
    if included_cells is None and report['counts']['draft_cells']:
        return 'ЕСТЬ ПРАВКИ'
    return 'ПРОВЕРЕНО'


def render_html(report, manifest=None):
    """Escape all participant/model text. Only locally generated citation anchors are links."""
    def text(value):
        if value is None: return '—'
        return escape(str(value), quote=True)
    def value(value):
        return text(json.dumps(value, ensure_ascii=False))
    def para(value, cls=''):
        return '<p class="' + cls + '">' + text(value) + '</p>' if value else ''
    refs = {r['id']: r for r in report['references']}
    def links(item):
        return '<div class="sources">' + ' · '.join('<a href="#' + key + '">' + text(refs[key]['file']) + ':' + str(refs[key]['line']) + '</a>' for key in item.get('references', [])) + '</div>'
    def table(headers, rows):
        return '<div class="table-wrap"><table><thead><tr>' + ''.join('<th>'+text(h)+'</th>' for h in headers) + '</tr></thead><tbody>' + ''.join('<tr>'+''.join('<td>'+text(c)+'</td>' for c in row)+'</tr>' for row in rows) + '</tbody></table></div>'
    packaged = manifest is not None
    included = manifest or {}
    seal = included.get('version', report['source_version'])
    stamp = included.get('stamp', report_stamp(report))
    generated = datetime.fromisoformat(report['generated_at']).strftime('%d.%m.%Y · %H:%M UTC')
    heading = 'Проверка комплекта' if packaged else 'Отчёт о проверке'
    body = '<header><div class="intro"><div class="brand">ОТК.ai <span>'+heading+'</span></div>'
    version = report.get('revision') or {}
    body += '<h1>'+text(version.get('base', report['name']))+'</h1>'
    body += para(('Исправленная копия · ' if version else '')+generated, 'muted')+'</div>'
    body += ('<div class="seal"><div>ОТК<span>.ai</span></div><b>'+text(stamp)+'</b>'
             '<small>№ '+text(seal[:8].upper())+'</small></div></header>')
    if report['unmapped']:
        body += para('Сверка таблиц не настроена. Проверены только доступные требования.', 'notice')
    if included.get('text_changes'):
        body += '<section class="notice"><h3>Изменения в копии</h3>'
        body += para('Выводы относятся к исходным документам. Перепроверьте новую версию после текстовых правок.')
        for edit in included['text_changes']:
            body += '<h4>'+text(edit['file'])+' · строка '+text(edit['line'])+'</h4>'
            body += '<p><del>'+text(edit['before'])+'</del><br><ins>'+text(edit['after'])+'</ins></p>'
        body += '</section>'
    elif not packaged and report['counts']['draft_cells']:
        body += para('Сводка учитывает проверенные черновики. Исходные таблицы не менялись.', 'notice')
    body += '<nav><a href="#summary">Сводка</a><a href="#results">Результаты</a><a href="#sources">Цитаты</a><a href="#versions">Версии</a><a href="#history">История</a></nav>'
    body += '<section id="summary"><h2>Сводка</h2><div class="figures">'
    for k,label in [('problems','Противоречия'), ('missing_inputs','Данные к уточнению'),
                    ('questions','Вопросы'), ('draft_cells','Правки в таблицах')]:
        body += '<div><b>'+text(report['metrics'][k]['value'])+'</b>'+label+'</div>'
    body += '</div>'
    if not report['counts_complete']:
        body += para('Проверка неполная. Прочерк означает, что итог ещё не установлен.', 'muted')
    first = next((f for s in report['sections'] for f in s['findings']
                  if f['status'] not in ('supported', 'no_issue') and f.get('action')), None)
    if first and not included.get('text_changes'):
        body += '<div class="priority"><h4>'+text(first['title'])+'</h4>'+para(first['action'])+'</div>'
    body += '<details><summary>Как читать сводку и какие проверки выполнены</summary>'
    body += table(['Показатель', 'Количество'], [(label, report['metrics'][key]['value']) for key, label in (
        ('problems','Проблемы и противоречия'),('missing_inputs','Недостающие данные'),('questions','Вопросы и уточнения'),
        ('draft_cells','Изменённые ячейки в черновиках'),('approved_drafts','Принятые версии черновиков'))])
    body += para(' '.join(report['notes']), 'muted')
    if report.get('csv_profiles'):
        body += table(['Исходные CSV', 'Строки', 'Столбцы', 'Пустые ячейки', 'Повторы строк'],
                      [(p['file'], p.get('rows', 'Ошибка чтения'), p.get('columns'), p.get('blanks'), p.get('repeats'))
                       for p in report['csv_profiles']])
        body += para('Пустые ячейки и точные повторы сами по себе не означают ошибку.', 'muted')
    if report['pending_review_count']:
        body += para('Выводов на ручной проверке: ' + str(report['pending_review_count']) + '. Они включены в вопросы и уточнения; наличие проблемы ещё не подтверждено.', 'notice')
    body += table(['Проверка','Состояние','Модель','Запуск'], [(MODES[s['mode']],STATES.get(s['state'],s['state']),s['model'] or '—',s['run_id'] or '—') for s in report['sections']])+'</details></section>'
    body += '<section id="results"><h2>Результаты проверок</h2>'
    for section in report['sections']:
        body += '<section class="review"><h3>'+text(MODES[section['mode']])+'</h3>'+para(STATES.get(section['state'],section['state']), 'badge')
        if section.get('created_at'): body += para('Дата запуска: '+timestamp(section['created_at']), 'muted')
        if section.get('model_policy'): body += para('Модели этапов: '+json.dumps(section['model_policy'],ensure_ascii=False), 'muted')
        if section.get('provisional'): body += para('Предварительные результаты: проверка неполная. Не считать этот раздел подтверждением отсутствия других проблем.', 'notice')
        if section['state'] in ('stale','failed','running','not_started'):
            body += para('Содержательные выводы этого запуска не включены. Более старый успешный результат не подставляется вместо последней попытки.')
        for n, finding in enumerate(section['findings'],1):
            body += '<article><h4>'+str(n)+'. '+text(finding['title'])+'</h4>'+para(CHECKS.get(finding['status'],finding['status']), 'muted')
            if finding.get('checks'):
                body += para(' · '.join(MODES[mode] for mode in finding['checks']), 'muted')
                body += para('; '.join(finding['locations']), 'muted')
            body += para(finding['text'])+para(finding.get('impact'))
            for detail in [finding, *finding.get('details', [])]:
                if detail.get('key'): body += para('Ключ записи: '+json.dumps(detail['key'],ensure_ascii=False))
                if detail.get('source_value') is not None: body += para('В таблице: '+json.dumps(detail.get('before'),ensure_ascii=False)+'; в источнике: '+json.dumps(detail['source_value'],ensure_ascii=False))
            if finding.get('action'): body += '<h5>Следующее действие</h5>'+para(finding['action'])
            if finding.get('question'): body += '<h5>Вопрос организатору</h5>'+para(finding['question'])
            if finding.get('proposal'): body += '<div class="notice"><h5>Предложение формулировки — не применено</h5>'+para(finding.get('target'))+para(finding['proposal'])+'</div>'
            body += links(finding)+'</article>'
        if section.get('next_steps'):
            body += '<details class="plans"><summary>План действий · '+str(len(section['next_steps']))+'</summary>'+para('Порядок и адресаты рекомендованы. Запросы не отправлены; новые требования и данные не создавались.', 'muted')
            for plan in section['next_steps']:
                body += '<article><h4>'+text(plan['title'])+'</h4>'+para(plan['context'],'muted')
                body += para('Кому адресовать: '+plan['owner'])+para('Следующее действие: '+plan['next_action'])
                if plan['dependency']: body += para(plan['dependency'],'notice')
                if plan['needed']: body += '<h5>Что уточнить или получить</h5><ul>'+''.join('<li>'+text(x)+'</li>' for x in plan['needed'])+'</ul>'
                body += '<h5>Что сделает агент</h5>'+para(plan['agent_action'])+'<h5>Когда вопрос решён</h5>'+para(plan['done_when'])
                if plan['request_text']: body += '<h5>Черновик запроса — не отправлен</h5><pre>'+text(plan['request_text'])+'</pre>'
                body += '</article>'
            body += '</details>'
        if section.get('baseline'): body += '<h4>Объявленный baseline</h4>'+table(['Показатель','Значение'],[(k,json.dumps(v,ensure_ascii=False)) for k,v in section['baseline'].items()])
        if section['changes']:
            body += '<h4>Проверенные изменения в копиях</h4>'+para('Исходники не перезаписаны. Принятие версии разрешает скачивание копии и не означает исправление всех замечаний.')
            for change in section['changes']:
                body += '<article>'+para(change['file']+' · строка '+str(change['line'])+' · '+change['column'])+'<div class="change"><code>'+value(change['before'])+'</code> → <code>'+value(change['after'])+'</code></div>'+links(change)+'</article>'
        if section['drafts']:
            body += '<h4>Решения по версиям</h4>'+table(['Файл','Версия','Решение','SHA-256'],[(d['file'],d['revision'],DECISIONS[d['decision']],d['sha256']) for d in section['drafts']])
        if section['coverage']: body += '<h4>Объём чтения материалов</h4>'+table(['Файл','Объём'],[(n,{'read':'Прочитан в контексте проверки','header_only':'Только заголовок CSV','truncated':'Прочитан частично','unavailable':'Недоступен'}.get(v,v)) for n,v in section['coverage'].items()])
        for limit in section['limitations']: body += para(limit,'muted')
        body += '</section>'
    body += '</section><section id="sources"><h2>Цитаты и исходные строки</h2>'+para('Номера относятся к физическим строкам конкретных версий файлов. Совпадение цитаты с файлом само по себе не гарантирует правильность интерпретации.', 'muted')
    for ref in report['references']:
        body += '<article id="'+ref['id']+'"><h3>'+text(ref['file'])+' · строка '+str(ref['line'])+'</h3><pre>'+text(ref['quote'])+'</pre>'+para('SHA-256: '+ref['sha256'],'hash')+'</article>'
    if not report['references']: body += para('Включённых проверенных цитат нет.')
    body += '</section><section id="versions"><h2>Версии материалов на момент формирования</h2>'+table(['Файл','Роль','SHA-256'],[(m['file'],m['role'],m['sha256']) for m in report['materials']])+'</section>'
    body += '<section id="history"><h2>История запусков</h2>'+table(['Дата (UTC)','Проверка','Состояние на момент экспорта','ID запуска'],[(timestamp(h['created_at']),MODES[h['mode']],STATES.get(h['state'],h['state']) if h['sources_current'] else 'Прежние материалы или правила',h['run_id']) for h in report['history']])+'</section>'
    body += '<footer><h2>Об отчёте</h2>'+para('Кейс: '+report['case_id'], 'muted')
    body += para(('Версия комплекта: ' if packaged else 'Версия исходников: ')+seal, 'hash')
    body += para('Штамп отражает результат проверки в указанном объёме. Решение о публикации принимает организатор.')
    body += ''.join(para(n) for n in report['notes'])+para('Отчёт — снимок на указанное время. Последующие изменения материалов и решений в него не попадут. Хеши позволяют сверить версии, но не являются электронной подписью.')+para('Для PDF откройте файл в браузере и выберите «Печать → Сохранить как PDF».','muted')+'</footer>'
    return '''<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src 'none'; base-uri 'none'; form-action 'none'">
<title>ОТК.ai — '''+text(report['name'])+'''</title><style>
'''+Path(__file__).with_name('report.css').read_text(encoding='utf-8')+'''</style></head><body><main>'''+body+'</main></body></html>'
