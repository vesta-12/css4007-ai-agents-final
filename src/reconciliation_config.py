"""Organizer-owned CSV mappings, separate from untrusted participant uploads."""
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path

POLICY_FILE = '_otk_reconciliation.md'
FIELDS = {'case_id', 'target', 'source', 'key_pairs', 'target_value', 'source_value',
          'source_id', 'trim_column', 'allowed_values', 'authority_note', 'source_hashes', 'base_revision'}


def digest(raw): return hashlib.sha256(raw).hexdigest()
def canonical(data): return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()


def paths(root, case_id):
    from case_catalog import list_case_materials
    list_case_materials(root, case_id)
    config = root / '.private/reconciliation' / (case_id + '.json')
    policy = root / 'cases' / case_id / POLICY_FILE
    if any(p.resolve() != p or p.is_symlink() for p in (config, policy)):
        raise ValueError('Небезопасное расположение настройки.')
    return config, policy


def revision(path): return digest(path.read_bytes()) if path.is_file() else None


def table_sources(root, case_id):
    from case_catalog import list_case_materials
    from case_tools import read_table, MAX_BYTES
    tables, hashes = [], {}
    for item in list_case_materials(root, case_id):
        name = item['file']
        if not name.lower().endswith('.csv'): continue
        path = root / 'cases' / case_id / name
        if path.stat().st_size > MAX_BYTES: raise ValueError('Таблица превышает лимит размера.')
        raw = path.read_bytes()
        try: table = read_table(raw)
        except (ValueError, UnicodeError): raise ValueError('Не удалось прочитать CSV: ' + name)
        tables.append({'file': name, 'columns': table['header'], 'rows': len(table['rows'])})
        hashes[name] = digest(raw)
    return tables, hashes


def validate(root, payload):
    from case_tools import read_table
    if not isinstance(payload, dict) or set(payload) != FIELDS:
        raise ValueError('Неполная настройка сопоставления.')
    case_id = payload['case_id']
    config, _ = paths(root, case_id)
    if fixed_profile(root, case_id) or case_id == 'attendance_demo':
        raise ValueError('Для этого демонстрационного кейса правила закреплены в проекте.')
    if payload['base_revision'] != revision(config):
        raise ValueError('Настройка изменилась. Откройте её заново.')
    schemas, hashes = table_sources(root, case_id)
    available = {t['file']: t for t in schemas}
    target, source = payload['target'], payload['source']
    if not isinstance(target, str) or not isinstance(source, str) or target == source or target not in available or source not in available:
        raise ValueError('Выберите две разные таблицы кейса.')
    selected_hashes = {name: hashes[name] for name in (target, source)}
    if payload['source_hashes'] != selected_hashes:
        raise ValueError('Таблицы изменились. Откройте настройку заново.')
    pairs = payload['key_pairs']
    if not isinstance(pairs, list) or not 1 <= len(pairs) <= 5:
        raise ValueError('Полный ключ должен содержать от 1 до 5 пар полей.')
    for pair in pairs:
        if (not isinstance(pair, dict) or set(pair) != {'target', 'source'} or
                not isinstance(pair['target'], str) or not isinstance(pair['source'], str) or
                pair['target'] not in available[target]['columns'] or pair['source'] not in available[source]['columns']):
            raise ValueError('Поля ключа должны существовать в выбранных таблицах.')
    keys, source_keys = [p['target'] for p in pairs], [p['source'] for p in pairs]
    if len(set(keys)) != len(keys) or len(set(source_keys)) != len(source_keys):
        raise ValueError('Одно поле не может участвовать в ключе дважды.')
    for field, table in [('target_value', target), ('source_value', source)]:
        if not isinstance(payload[field], str) or payload[field] not in available[table]['columns']:
            raise ValueError('Выберите существующее поле: ' + field)
    if payload['target_value'] in keys or payload['source_value'] in source_keys:
        raise ValueError('Заполняемое значение не должно быть частью ключа.')
    trim = payload['trim_column']
    if trim is not None and (not isinstance(trim, str) or trim not in keys):
        raise ValueError('Нормализовать можно только выбранное поле ключа.')
    allowed = payload['allowed_values']
    if allowed is not None and (not isinstance(allowed, list) or not 1 <= len(allowed) <= 100 or
        any(not isinstance(v, str) or not v or len(v) > 200 for v in allowed) or len(set(allowed)) != len(allowed)):
        raise ValueError('Допустимые значения: до 100 разных непустых строк.')
    note = payload['authority_note']
    if not isinstance(note, str) or not 10 <= len(note.strip()) <= 1500 or any(ord(c) < 32 and c not in '\n\t' for c in note):
        raise ValueError('Кратко объясните, почему выбранному источнику можно доверять (10–1500 символов).')
    if payload['source_id'] is not None and (not isinstance(payload['source_id'], str) or payload['source_id'] not in available[source]['columns']):
        raise ValueError('Выберите поле идентификатора или номера строк.')
    register = read_table((root/'cases'/case_id/source).read_bytes())
    ids = [r[payload['source_id']] for r in register['rows']] if payload['source_id'] is not None else []
    if any(not i.strip() for i in ids) or len(ids) != len(set(ids)):
        raise ValueError('Идентификаторы записей источника должны быть непустыми и уникальными.')
    normalized = dict(payload, authority_note=note.strip())
    return normalized


def profile_and_text(data):
    key = [p['target'] for p in data['key_pairs']]
    source_key = [p['source'] for p in data['key_pairs']]
    # JSON quoting keeps unusual column/file names within a single evidence line.
    mapping = json.dumps(data['key_pairs'], ensure_ascii=False, sort_keys=True)
    policy = {
        'authority': 'Организатор назначил ' + json.dumps(data['source'], ensure_ascii=False) + ' подтверждающим источником. Отсутствие записи не означает отсутствие события.',
        'fill_from_register': 'Соответствие полей полного ключа: ' + mapping + '. Заполнять только пустое ' + json.dumps(data['target_value'], ensure_ascii=False) + ' значением ' + json.dumps(data['source_value'], ensure_ascii=False) + ' при единственном совпадении и уникальном целевом ключе. Непустые значения не перезаписывать. Допустимые значения: ' + json.dumps(data['allowed_values'], ensure_ascii=False) + ' (null — любое непустое значение).',
        'trim_key': 'Организатор разрешил удалять только внешние пробелы в поле ' + json.dumps(data['trim_column'], ensure_ascii=False) + ' целевой таблицы, сохраняя ведущие нули, регистр и внутренние символы. Требуются отсутствие коллизий и единственная подтверждающая запись.' if data['trim_column'] else '',
    }
    lines = ['# Правила сопоставления · решение организатора', '',
             'Это настройка организатора через интерфейс, а не утверждение из исходного брифа. Подлинность источника автоматически не устанавливалась.', '',
             'Обоснование организатора: ' + json.dumps(data['authority_note'], ensure_ascii=False), '',
             policy['authority'], policy['fill_from_register']]
    if policy['trim_key']: lines.append(policy['trim_key'])
    text = ('\n'.join(lines)+'\n').encode()
    profile = {'target': data['target'], 'source': data['source'], 'key': key, 'source_key': source_key,
               'trim_column': data['trim_column'], 'target_value': data['target_value'], 'source_value': data['source_value'],
               'source_id': data['source_id'], 'allowed_values': data['allowed_values'], 'policy_file': POLICY_FILE,
               'policy': policy, 'conflict_reason': 'conflicting_existing_value', 'origin': 'organizer'}
    return profile, text


def fixed_profile(root, case_id):
    from case_profiles import PROFILES
    if case_id in PROFILES:
        return case_id
    from case_ingest import case_metadata
    key = case_metadata(root, case_id).get('revision', {}).get('fixed_profile')
    return key if isinstance(key, str) and key in PROFILES else None


def load_profile(root, case_id):
    import copy
    from case_profiles import PROFILES
    key = fixed_profile(root, case_id)
    if key:
        return copy.deepcopy(PROFILES[key])
    try:
        config, policy = paths(root, case_id)
        if not config.is_file() or config.stat().st_size > 50000: return None
        saved = json.loads(config.read_text())
        candidate = dict(saved['configuration'], base_revision=revision(config))
        normalized = validate(root, candidate)
        profile, text = profile_and_text(normalized)
        if saved['policy_sha256'] != digest(text) or not policy.is_file() or policy.read_bytes() != text:
            return None
        return profile
    except (ValueError, OSError, KeyError, TypeError):
        return None


def settings(root, case_id):
    from case_profiles import PROFILES
    config, _ = paths(root, case_id)
    tables, hashes = table_sources(root, case_id)
    fixed = bool(fixed_profile(root, case_id)) or case_id == 'attendance_demo'
    saved = None
    if not fixed and config.is_file() and config.stat().st_size <= 50000:
        try: saved = json.loads(config.read_text()).get('configuration')
        except (ValueError, AttributeError): pass
    active = load_profile(root, case_id) if not fixed else PROFILES.get(fixed_profile(root, case_id))
    return {'case_id': case_id, 'tables': tables, 'source_hashes': hashes, 'base_revision': revision(config),
            'configuration': saved, 'locked': fixed, 'status': 'fixed' if fixed else 'active' if active else 'stale' if config.exists() else 'not_configured'}


def preview(root, payload):
    from case_tools import CaseRun, read_table
    data = validate(root, payload)
    profile, text = profile_and_text(data)
    run = CaseRun(data['case_id'])
    run.profile = profile
    references = {rule: [{'file': POLICY_FILE, 'line': i, 'quote': line}
                         for i, line in enumerate(text.decode().splitlines(), 1)
                         if line in ([profile['policy'][rule], profile['policy']['authority']] if rule == 'fill_from_register' else [profile['policy'][rule]]) and line]
                  for rule in ('trim_key', 'fill_from_register')}
    findings = run.reconciliation_findings({n:read_table(run.raw[n]) for n in (profile['target'],profile['source'])}, policy_refs=references)
    warnings = []
    if data['allowed_values'] is not None:
        observed = {r[data['source_value']] for r in read_table(run.raw[data['source']])['rows'] if r[data['source_value']].strip()}
        if observed and not observed.intersection(data['allowed_values']):
            warnings.append('Ни одно непустое значение выбранного источника не входит в допустимый список. '
                            'Заполнение ячеек будет заблокировано. Проверьте поле и список: каждое значение вводится с новой строки; '
                            'строка «returned и not_returned» считается одним значением.')
    # Revalidate bytes immediately before reporting the preview.
    validate(root, data)
    return {'preview_id': digest(canonical(data)), 'configuration': data, 'warnings': warnings,
            'repairable_now': sum(f['repairable'] for f in findings), 'needs_decision': sum(not f['repairable'] for f in findings),
            'findings_count': len(findings), 'sample': [{k:f.get(k) for k in ('file','line','column','before','after','reason','repairable')} for f in findings[:20]],
            'notes': ['Предпросмотр ничего не изменяет. После нормализации ключей могут появиться дополнительные подтверждённые заполнения.',
                      'Правила не разрешают перезапись непустых значений, удаление дубликатов или генерацию недостающих данных.']}


def atomic_write(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.resolve() != path: raise ValueError('Небезопасный путь настройки.')
    fd, name = tempfile.mkstemp(dir=path.parent, prefix='.mapping-')
    try:
        with os.fdopen(fd, 'wb') as f: f.write(raw)
        os.replace(name, path)
    finally:
        if os.path.exists(name): os.unlink(name)


def save(root, payload):
    if not isinstance(payload, dict) or set(payload) != {'configuration', 'preview_id', 'confirmed_authority'} or payload['confirmed_authority'] is not True:
        raise ValueError('Подтвердите выбор источника и правил переноса.')
    checked = preview(root, payload['configuration'])
    if payload['preview_id'] != checked['preview_id']:
        raise ValueError('Настройка изменилась после предпросмотра. Проверьте её ещё раз.')
    data = checked['configuration']
    config, policy = paths(root, data['case_id'])
    if policy.exists():
        if not config.is_file(): raise ValueError('Файл правил уже существует и не принадлежит настройке. Он не будет перезаписан.')
        old = json.loads(config.read_text())
        if digest(policy.read_bytes()) != old.get('policy_sha256'):
            raise ValueError('Файл правил был изменён вручную. Сначала разберите изменения.')
    _, text = profile_and_text(data)
    old_policy = policy.read_bytes() if policy.exists() else None
    try:
        atomic_write(policy, text)
        atomic_write(config, canonical({'configuration': data, 'policy_sha256': digest(text)}))
    except Exception:
        if old_policy is None: policy.unlink(missing_ok=True)
        else: atomic_write(policy, old_policy)
        raise
    return settings(root, data['case_id'])
