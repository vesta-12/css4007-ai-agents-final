"""Actionable next steps derived from verified findings, without model calls or edits.

Plans are a presentation layer: historical tool outcomes remain unchanged, so
archive replay and exact-version approvals retain their original meaning.
"""
import csv
import json

from archive_replay import restore
from case_tools import fingerprint
from evidence_audit import seal_references
from finding_groups import distinct_refs


def literal(value):
    return json.dumps(value, ensure_ascii=False)


def grouped_plans(findings, plans):
    """One task per case issue, built only from validated, available plans."""
    lookup = {(p['run_id'], p['index']): p for p in plans}
    result = []
    for finding in findings:
        parts = [lookup[(m['run_id'], m['index'])] for m in finding['members']
                 if (m['run_id'], m['index']) in lookup]
        if not parts:
            continue
        if len(parts) == 1:
            result.append(parts[0])
            continue
        main = dict(parts[0])
        def unique(field, separator):
            return separator.join(dict.fromkeys(p[field] for p in parts if p.get(field)))
        main['references'] = distinct_refs(r for p in parts for r in p['references'])
        main['phase'] = min(p['phase'] for p in parts)
        main['context'] = '; '.join(f"{ref['file']}, строка {ref['line']}" for ref in main['references']
                                   if not ref['file'].startswith('_otk_'))
        keys = list(dict.fromkeys(p['context'].partition('; ключ: ')[2] for p in parts if p['mode'] == 'tables'))
        if len(keys) == 1 and keys[0]:
            main['context'] += '; ключ: ' + keys[0]
        main['owner'] = unique('owner', '; ')
        main['needed'] = list(dict.fromkeys(v for p in parts for v in p['needed']))
        main['dependency'] = unique('dependency', ' ')
        # Preserve the specific instructions without concatenating repeated
        # generic descriptions of the agent and verification in the UI.
        if main['mode'] == 'documents':
            main['needed'] = list(dict.fromkeys(main['needed'] + [
                p['next_action'] for p in parts[1:] if p['mode'] == 'tables'
                and p['next_action'] != main['next_action']]))
        if main['request_text']:
            main['request_text'] = '\n'.join(['Просьба уточнить замечание: ' + main['title'],
                main['context'], main['next_action'], *main['needed'],
                'Укажите основание решения. Если данных нет, сообщите об этом.'])
        result.append(main)
    return sorted(result, key=lambda p: (p['phase'], p['mode'], p['index']))


def table_plan(item, profile):
    reason = item['reason']
    target, source = profile['target'], profile['source']
    keys = item.get('key', {})
    key_text = ', '.join(k+'='+literal(v) for k,v in keys.items())
    source_key = {src: keys.get(dst) for dst,src in zip(profile['key'],profile.get('source_key',profile['key']))}
    target = item.get('file') or target
    where = f"{target}, строка {item['line']}; ключ: {key_text}"
    source_where = f"{source}, ключ: "+', '.join(k+'='+literal(v) for k,v in source_key.items())
    plan = dict(title=item['title'], owner='Организатор кейса', phase=2, category='decision',
        next_action=item['action'], needed=[], can_fix=False,
        agent_action='Агент повторит сопоставление после уточнения материалов. Самостоятельно выбирать спорные значения он не может.',
        done_when='Основание решения отражено в материалах, затем повторная проверка не воспроизводит замечание.',
        context=where, references=[{'file':target,'line':item['line']}]+list(item.get('evidence',[])),
        dependency='')
    if item.get('source'): plan['references'].append(item['source'])
    plan['references'].extend(item.get('source_rows',[]))
    if reason in ('surrounding_whitespace','authoritative_match') and item.get('decision')=='draft_available':
        plan.update(phase=3,category='repair',can_fix=True,owner='Организатор: разрешить создание черновика',
            next_action=f"Создать черновик: {item['column']} {literal(item.get('before'))} → {literal(item.get('proposed'))}.",
            needed=['Разрешение на создание исправленных черновиков в запуске проверки.'],
            agent_action='Агент может внести эту правку в копию по действующему правилу и повторно проверить таблицы.',
            done_when='Повторная проверка подтверждает правку; организатор проверил и принял конкретную версию CSV.')
    elif reason == 'incomplete_target_key':
        missing=[k for k,v in keys.items() if not str(v).strip()]
        plan.update(phase=1,category='key',owner='Владелец целевой таблицы',
            next_action='Уточнить отсутствующие части ключа: '+', '.join(missing)+'.',
            needed=['Подтверждённые значения полей '+', '.join(missing)+' для указанной строки.'],
            dependency='Сначала восстановить полный ключ. Поиск подтверждающей записи по неполному ключу не разрешён.')
    elif reason in ('trim_blocked_by_policy_or_key_ambiguity','blocked_by_key_normalization'):
        plan.update(phase=1,category='key',owner='Владелец данных и организатор',
            next_action='Проверить нормализацию ключа: правило, возможные совпадения после удаления пробелов и подтверждающую запись.',
            needed=['Решение, относятся ли совпадающие ключи к одной записи, и явное правило нормализации.'],
            dependency='Заполнение значения зависит от разрешения проблемы ключа; новую запись пока не запрашивать.')
    elif reason == 'missing_authority':
        plan.update(phase=1,category='rule',next_action='Согласовать, какой источник подтверждает значение и по какому полному ключу перенос допустим.',
            needed=[f'Подтверждение роли {source}, соответствия полей ключа и правила заполнения только пустых значений.'],
            dependency='До согласования источника перенос значений заблокирован.')
    elif reason == 'duplicate_target_key':
        plan.update(phase=1,category='key',owner='Владелец целевой таблицы',
            next_action='Уточнить, почему полный ключ повторяется: это разные события или повтор одной записи.',
            needed=['Обоснование уникальности ключа; при разных событиях — подтверждённое различающее поле.'],
            dependency='Сначала разрешить повтор целевого ключа. Автоматическое удаление или объединение строк не разрешено.')
    elif reason == 'ambiguous_source_key':
        rows=item.get('source_rows',[])
        plan.update(owner='Владелец подтверждающего источника',category='conflict',
            next_action='Указать достоверную запись или согласовать более точный ключ сопоставления.',
            needed=[source_where, 'Конфликтующие строки: '+', '.join(str(r['line']) for r in rows)+'.',
                    'Обоснование выбора; одинаковые значения в нескольких строках сами по себе не устраняют неоднозначность.'])
    elif reason in ('conflicting_existing_value','conflicting_existing_price'):
        plan.update(owner='Владельцы обоих источников',category='conflict',
            next_action='Согласовать достоверное значение и исправить соответствующий источник с указанием основания.',
            needed=[f"В {target}: {literal(item.get('before'))}; в {source}: {literal(item.get('source_value'))}.",source_where],
            agent_action='Агент покажет расхождение и перепроверит обновлённые файлы. Непустые значения автоматически не перезаписывает.')
    elif reason == 'invalid_source_value':
        allowed=profile.get('allowed_values')
        plan.update(owner='Владелец подтверждающего источника',category='source',
            next_action='Исправить недопустимое значение в подтверждающем источнике по фактической записи.',
            needed=[source_where, f"Поле {profile['source_value']}; текущее значение: {literal(item.get('proposed'))}.",
                    'Допустимые значения: '+literal(allowed)+'.' if allowed is not None else 'Нужно непустое значение, а не одни пробелы.'],
            agent_action='После получения корректного источника агент сможет заново проверить возможность заполнения пустой ячейки. Значение не угадывается.')
    elif reason == 'unconfirmed_existing_value':
        plan.update(owner='Владельцы обоих источников',category='data',
            next_action='Запросить основание существующего значения по полному ключу; отсутствие подтверждения не считать доказательством ошибки.',
            needed=[source_where, f"В {target}: {profile['target_value']} = {literal(item.get('before'))}."],
            agent_action='Агент сохранит непустое значение и повторит сверку после уточнения источника. Перезапись и удаление запрещены.')
    elif reason == 'missing_or_ambiguous_confirmation':
        present=bool(item.get('source'))
        plan.update(owner='Владелец подтверждающего источника',category='data',
            next_action=(f"Уточнить пустое значение {profile['source_value']} в имеющейся записи." if present else 'Запросить подтверждающую запись именно для полного ключа.'),
            needed=[source_where, f"Поле {profile['source_value']} и подтверждение его значения."],
            agent_action='Агент сохранит пропуск и повторит сопоставление после обновления источника. Отсутствие записи в выборке не означает отсутствие события.')
    plan['request_text']='\n'.join(['Нужно уточнение по данным.',where,plan['next_action'],*plan['needed'],
        'Просьба предоставить фактическое основание решения. Если данных нет, сообщите об этом; подставлять вымышленные значения не нужно.'])
    if plan['can_fix']: plan['request_text']='' # No external request is needed for a permitted local repair.
    return plan


def document_plan(check):
    audited=check.get('semantic_status')=='model_reviewed'
    if audited and check['status']=='supported': return None
    refs=check.get('evidence',[])
    plan=dict(title=check['requirement'] if audited else 'Проверить основание вывода',
        owner='Автор условий и организатор кейса',phase=2,category='document',can_fix=False,
        next_action=check.get('action','') if audited else 'Сверить приведённые источники и подтвердить либо отклонить вывод.',
        needed=[check['question']] if audited and check.get('question') else [],
        context='; '.join(f"{r['file']}, строка {r['line']}" for r in refs),references=refs,dependency='',
        agent_action='Агент повторно проверит согласованность обновлённых материалов. Изменять условия и критерии без решения организатора не может.',
        done_when='Организатор зафиксировал решение в материалах; повторная проверка подтверждает согласованность в указанном объёме.')
    if not audited:
        plan.update(phase=1,category='evidence',done_when='Вывод проверен по источникам и явно подтверждён либо отклонён; до этого не использовать его как установленный факт.')
    if audited and check.get('proposed_wording'):
        plan['needed'].append('Решение по предложенной формулировке; это предложение, а не применённое изменение.')
    plan['request_text']='\n'.join(['Просьба уточнить условия кейса.',plan['context'],plan['next_action'],*plan['needed']])
    return plan


def plans_for_record(record, run):
    """Fail closed on stale sources and invalid results; never persist derived prose into trace."""
    response={'state':'unavailable','items':[], 'note':'План появится после проверки актуальных материалов.', 'model_calls':0}
    if record.get('state')!='finished' or record.get('source_hashes')!={n:fingerprint(b) for n,b in run.raw.items()}:
        return response
    outcome=(record.get('result') or {}).get('outcome') or {}
    items=[]
    try:
        if record['mode']=='tables':
            if outcome.get('status') in ('partial','failed'): return response
            restored=restore(record,require_export=False)
            for index,item in enumerate(restored['result']['outcome'].get('recommendations',[])):
                items.append(dict(table_plan(item,restored['run'].profile),index=index))
        elif record['mode']=='documents':
            for check in outcome.get('document_checks',[]):
                for ref in check.get('evidence',[]):
                    if ref.get('source_sha256',record['source_hashes'].get(ref.get('file'))) != record['source_hashes'].get(ref.get('file')):
                        raise ValueError('Changed reference hash')
            checks=seal_references(outcome.get('document_checks',[]),run)
            for index,check in enumerate(checks):
                plan=document_plan(check)
                if plan: items.append(dict(plan,index=index))
        elif record['mode']=='spread':
            # Legacy spread report has no semantic audit. Request verification instead of strengthening its claim.
            checks=seal_references([dict(evidence=outcome.get('evidence',[]))],run)
            check=dict(checks[0], requirement='Выполнимость расчёта спреда',semantic_status='unresolved')
            if outcome.get('report_status')!='no_issue': items.append(dict(document_plan(check),index=0))
        for item in items:
            item.update(run_id=record['run_id'],mode=record['mode'],id=record['run_id']+'-'+str(item['index']))
        # Key/rule questions precede source requests, permitted repairs come last.
        # Stable ordering is a work sequence, not an invented risk score.
        items.sort(key=lambda p:(p['phase'],p['index']))
        run.check_sources()
        response.update(state='ready',items=items,note='Предложенный порядок работы и роли адресатов; задачи никому автоматически не назначены. Тексты запросов не отправлены.')
    except (ValueError,OSError,KeyError,TypeError,IndexError,AttributeError,csv.Error):
        response['note']='Не удалось подтвердить основания рекомендаций. Повторите проверку источников и результата.'
    return response
