"""Local, atomic case imports. Uploaded files cannot supply execution policies."""
import base64
import binascii
import csv
import hashlib
import io
import json
from pathlib import Path
import re
import shutil
import threading
import unicodedata
import uuid
import xml.etree.ElementTree as ET
import zipfile
import zlib

from case_tools import read_table

MAX_FILE = 512000
MAX_TOTAL = 5 * 1024 * 1024
MAX_FILES = 20
ROLES = {'brief': 'Условия кейса', 'rubric': 'Критерии оценки', 'dictionary': 'Описание данных',
         'data': 'Таблица данных', 'attachment': 'Дополнительный материал'}
IMPORT_LOCK = threading.Lock()
SCOPE_NAME = '_otk_import_scope.md'


def read_docx(raw):
    ns = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            names = archive.namelist()
            if len(names) != len(set(names)) or len(names) > 500:
                raise ValueError('Некорректная структура DOCX.')
            info = archive.getinfo('word/document.xml')
            if info.file_size > 8_000_000:
                raise ValueError('Текст DOCX слишком большой.')
            if any(n.startswith(('word/header', 'word/footer', 'word/footnotes', 'word/endnotes')) and n.endswith('.xml') for n in names):
                raise ValueError('В DOCX есть колонтитулы или сноски. Экспортируйте полный текст в TXT, чтобы не потерять содержание.')
            document = ET.fromstring(archive.read(info))
            if any(document.findall('.//w:' + tag, ns) for tag in ('ins', 'del', 'moveFrom', 'moveTo', 'drawing', 'pict', 'object', 'txbxContent', 'altChunk', 'sdt', 'fldSimple', 'fldChar', 'sym')):
                raise ValueError('DOCX содержит правки, изображения или встроенные объекты. Подготовьте текстовую версию с их описанием.')
            if any(node.tag.rsplit('}', 1)[-1] in {'oMath', 'oMathPara', 'AlternateContent'} for node in document.iter()):
                raise ValueError('В DOCX есть формулы или альтернативные блоки. Подготовьте полную текстовую версию.')
            def paragraph(p):
                return ''.join((x.text or '') if x.tag.endswith('}t') else ' ' if x.tag.endswith(('}tab', '}br', '}cr')) else '' for x in p.iter()).strip()
            body = document.find('w:body', ns)
            if body is None:
                raise ValueError('В DOCX нет основного текста.')
            allowed = {'p', 'tbl', 'sectPr'}
            if any(node.tag.rsplit('}', 1)[-1] not in allowed for node in body):
                raise ValueError('DOCX содержит неподдерживаемые блоки. Подготовьте полную текстовую версию.')
            blocks = []
            for node in body:
                if node.tag.endswith('}p'):
                    text = paragraph(node)
                    if text: blocks.append(text)
                elif node.tag.endswith('}tbl'):
                    if node.findall('.//w:tbl', ns):
                        raise ValueError('Вложенные таблицы DOCX нужно предварительно преобразовать в текст.')
                    for row in node.findall('w:tr', ns):
                        blocks.append(' | '.join(' / '.join(paragraph(p) for p in cell.findall('w:p', ns)) for cell in row.findall('w:tc', ns)))
            return ('\n\n'.join(blocks) + '\n').encode()
    except (zipfile.BadZipFile, zlib.error, EOFError, KeyError, ET.ParseError, RuntimeError) as exc:
        raise ValueError('Не удалось прочитать DOCX. Проверьте файл.') from exc


def case_metadata(root, case_id):
    if not isinstance(case_id, str) or not re.fullmatch(r'upload_[a-f0-9]{24}', case_id):
        return {}
    path = root / '.private/uploads' / case_id / 'metadata.json'
    if path.is_symlink() or path.resolve() != path or not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text())
        return data if data.get('id') == case_id else {}
    except (OSError, ValueError, AttributeError):
        return {}


def material_suffix(name):
    """Validate participant filenames before preview, storage or later ZIP export."""
    if (not isinstance(name, str) or len(name) > 140 or not name.strip() or name.startswith('.') or
            any(c in name for c in ':/\\\x00') or any(ord(c) < 32 for c in name) or
            name != unicodedata.normalize('NFC', name) or name.casefold() in {SCOPE_NAME.casefold(), "_otk_reconciliation.md"}):
        raise ValueError('Переименуйте файл. Уберите двоеточия, разделители пути и служебные имена.')
    suffix = Path(name).suffix.lower()
    if suffix not in {'.md', '.txt', '.csv', '.docx'}:
        raise ValueError('Пока поддерживаются MD, TXT, CSV и DOCX. Другие форматы нужно предварительно преобразовать.')
    return suffix


def import_case(root, payload, *, revision=None):
    root = Path(root).resolve()
    if not isinstance(payload, dict) or set(payload) != {'name', 'files'}:
        raise ValueError('Укажите название и материалы кейса.')
    title = payload['name']
    if not isinstance(title, str) or not 1 <= len(title.strip()) <= 100 or any(ord(c) < 32 for c in title):
        raise ValueError('Название должно содержать от 1 до 100 символов.')
    files = payload['files']
    if not isinstance(files, list) or not 1 <= len(files) <= MAX_FILES:
        raise ValueError('Добавьте от 1 до 20 файлов.')
    originals, views, mapping, occupied, total = {}, {}, [], set(), 0
    for item in files:
        if not isinstance(item, dict) or set(item) != {'name', 'content', 'role'}:
            raise ValueError('Некорректный материал.')
        name = item['name']
        suffix = material_suffix(name)
        if not isinstance(item['role'], str) or item['role'] not in ROLES or not isinstance(item['content'], str) or len(item['content']) > MAX_FILE * 4 // 3 + 8:
            raise ValueError('Проверьте роль и размер файла: максимум 500 КБ на материал.')
        try:
            raw = base64.b64decode(item['content'], validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError('Повреждённое содержимое файла.') from exc
        total += len(raw)
        if not raw or len(raw) > MAX_FILE or total > MAX_TOTAL:
            raise ValueError('Лимит: 500 КБ на файл и 5 МБ на кейс. Пустые файлы не принимаются.')
        view = name + '.txt' if suffix == '.docx' else name
        if name.casefold() in occupied or view.casefold() in occupied:
            raise ValueError('Имена файлов или их текстовых представлений совпадают.')
        occupied.update({name.casefold(), view.casefold()})
        converted = read_docx(raw) if suffix == '.docx' else raw
        try:
            text = converted.decode('utf-8-sig')
        except UnicodeDecodeError as exc:
            raise ValueError('Текстовые файлы должны быть в UTF-8.') from exc
        if not text.strip() or '\x00' in text or len(converted) > MAX_FILE:
            raise ValueError('Проверьте текст: он пустой, содержит бинарные данные или превышает лимит.')
        if suffix == '.csv':
            try: read_table(converted)
            except (ValueError, csv.Error) as exc:
                raise ValueError('CSV не читается как таблица с заголовком и разделителем-запятой: ' + name) from exc
        originals[name], views[view] = raw, converted
        mapping.append({'original': name, 'view': view, 'role': item['role'], 'converted': suffix == '.docx',
                        'original_sha256': hashlib.sha256(raw).hexdigest(), 'view_sha256': hashlib.sha256(converted).hexdigest()})
    if not any(Path(n).suffix.lower() in {'.md', '.txt'} for n in views):
        raise ValueError('Добавьте условия кейса в MD, TXT или DOCX, чтобы сопоставить требования с данными.')
    scope = ['# Состав загруженного кейса', '', 'Роли файлов служат для навигации и не задают разрешения на исправления.',
             'Оригиналы сохранены отдельно без изменений. DOCX представлен текстом абзацев и строк таблиц; номера строк относятся к текстовой версии.',
             'Внешние ссылки не открывались. Наличие файла не означает, что он уже проверен.', '']
    scope.extend(json.dumps({'original': m['original'], 'view': m['view'], 'role': ROLES[m['role']]}, ensure_ascii=False) for m in mapping)
    views[SCOPE_NAME] = ('\n'.join(scope) + '\n').encode()
    case_id = 'upload_' + uuid.uuid4().hex[:24]
    private = root / '.private/uploads' / case_id
    folder = root / 'cases' / case_id
    for path in (private, folder):
        if any(p.is_symlink() for p in [path, *path.parents]):
            raise ValueError('Небезопасное расположение материалов.')
    with IMPORT_LOCK:
        ignore = root / '.gitignore'
        if ignore.is_symlink(): raise ValueError('Нельзя обновить исключения локальных материалов.')
        old = ignore.read_text() if ignore.exists() else ''
        additions = [line for line in ('/.private/', '/cases/upload_*/') if line not in old.splitlines()]
        if additions: ignore.write_text(old.rstrip() + '\n\n# Local user imports\n' + '\n'.join(additions) + '\n')
        private.mkdir(parents=True, exist_ok=False)
        staging = private / 'prepared'
        try:
            (private / 'originals').mkdir()
            staging.mkdir()
            for name, raw in originals.items(): (private / 'originals' / name).write_bytes(raw)
            for name, raw in views.items(): (staging / name).write_bytes(raw)
            metadata = {'id': case_id, 'name': title.strip(), 'materials': mapping}
            # Only internal versioning may supply lineage, never a browser upload.
            if revision is not None:
                metadata['revision'] = revision
            (private / 'metadata.json').write_text(json.dumps(metadata, ensure_ascii=False, indent=2))
            folder.parent.mkdir(parents=True, exist_ok=True)
            staging.rename(folder)
        except Exception:
            shutil.rmtree(private)
            raise
    return {'id': case_id, 'name': title.strip(), 'materials': mapping, 'originals_preserved': True,
            'model_called': False, 'warnings': ['Таблицы доступны для анализа; правила автоматического сопоставления для нового кейса ещё не настроены.'] if any(n.lower().endswith('.csv') for n in views) else []}


def unpack_materials(payload):
    """Expand in memory, never extract paths, and leave final validation to import_case."""
    if not isinstance(payload, dict) or set(payload) != {'content'} or not isinstance(payload['content'], str):
        raise ValueError('Нужен один ZIP с материалами.')
    files, seen, total = [], set(), 0
    try:
        data = base64.b64decode(payload['content'], validate=True)
        if len(data) > MAX_TOTAL:
            raise ValueError('Архив превышает 5 МБ.')
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if len(archive.infolist()) > 100:
                raise ValueError('Слишком много записей в ZIP.')
            for info in archive.infolist():
                parts = info.filename.split('/')
                if any(part in {'.', '..'} for part in parts) or not parts[0] or '\\' in info.filename or (info.external_attr >> 28) == 10:
                    raise ValueError('В архиве есть небезопасный путь или ссылка.')
                if info.is_dir() or '__MACOSX' in parts or parts[-1] == '.DS_Store' or parts[-1].startswith('._'):
                    continue
                name = unicodedata.normalize('NFC', parts[-1])
                if name.casefold() in seen:
                    raise ValueError('В архиве повторяется имя файла: ' + name)
                material_suffix(name)
                total += info.file_size
                if not 0 < info.file_size <= MAX_FILE or total > MAX_TOTAL or len(files) >= MAX_FILES:
                    raise ValueError('Лимит: 20 непустых файлов, до 500 КБ каждый, 5 МБ суммарно.')
                if info.flag_bits & 1 or info.compress_type not in (zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED):
                    raise ValueError('Нужен обычный ZIP без пароля.')
                with archive.open(info) as file:
                    raw = file.read(MAX_FILE + 1)
                    if len(raw) != info.file_size:
                        raise ValueError('Неверный размер файла в архиве.')
                files.append({'name': name, 'content': base64.b64encode(raw).decode('ascii')})
                seen.add(name.casefold())
    except (zipfile.BadZipFile, zlib.error, RuntimeError, EOFError, binascii.Error, UnicodeError, OSError) as exc:
        raise ValueError('Не удалось прочитать ZIP с материалами.') from exc
    if not files:
        raise ValueError('В архиве нет материалов.')
    return {'files': files}
