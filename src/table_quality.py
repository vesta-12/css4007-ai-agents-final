"""Deterministic field checks. Only declared domains and calendar fields impose types."""
from collections import Counter
from datetime import date
import re


def invalid_date(name, value):
    if not (name.lower().endswith('_date') or name.lower() == 'date'):
        return False
    if not re.fullmatch(r'\d{4}-\d\d-\d\d', value):
        return name.lower() == 'trade_date'
    try:
        date.fromisoformat(value)
    except ValueError:
        return True
    return False


def valid_value(profile, column, value):
    if not value.strip():
        return False
    if column in ('trade_price', 'indicative_price', 'last_trade_price'):
        if not re.fullmatch(r'[0-9]+(?:\.[0-9]+)?', value):
            return False
    allowed = profile['allowed_values']
    return column not in (profile['target_value'], profile['source_value']) or allowed is None or value in allowed


def problem(file, line, key, reason, column=None, before=None):
    return dict(file=file, line=line, key=key, reason=reason, column=column, before=before,
                rule=None, repairable=False, evidence=[])


def invalid_key(row, key):
    return next((k for k in key if not row[k].strip() or invalid_date(k, row[k])), None)


def invalid_source_rows(profile, table, key):
    uid = profile['source_id']
    counts = Counter(r[uid] for r in table['rows']) if uid else {}
    for i, row in enumerate(table['rows']):
        field = invalid_key(row, key)
        if field:
            yield i, field, 'invalid_source_key'
        elif uid and (not row[uid].strip() or counts[row[uid]] != 1):
            yield i, uid, 'invalid_record_id'
