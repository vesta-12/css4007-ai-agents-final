"""Evidence-bound product results. Model prose never grants a successful edit."""

DATA_ERRORS = {'conflicting_existing_value', 'conflicting_existing_price', 'invalid_source_value',
               'invalid_target_value', 'invalid_date', 'invalid_source_key', 'invalid_record_id',
               'duplicate_source_key', 'invalid_source_field', 'empty_table'}

REASONS = {
    "invalid_date": ("Некорректная дата", "Проверьте формат даты и календарный день в исходной записи."),
    "invalid_target_value": ("Значение вне допустимого диапазона", "Сверьте тип и допустимые значения со словарём. Заполненное поле оставлено без изменений."),
    "invalid_source_field": ("Некорректное значение источника", "Уточните тип и допустимые значения по исходной записи."),
    "invalid_source_key": ("Неверный ключ источника", "Проверьте все части ключа, включая календарные даты."),
    "invalid_record_id": ("Неоднозначный идентификатор записи", "Укажите непустой уникальный идентификатор строки источника."),
    "duplicate_source_key": ("Повтор ключа в источнике", "Уточните, какая запись является подтверждающей."),
    "empty_table": ("В таблице нет записей", "Проверьте выгрузку: файл содержит только заголовок."),
    "unconfirmed_existing_value": ("Заполненное значение не подтверждено", "Запросить основание для существующего значения по полному ключу. Сохранить значение: отсутствие записи в частичной выборке не доказывает ошибку или отсутствие события."),
    "surrounding_whitespace": ("Внешние пробелы в ключе", "Создать черновик с нормализованным ключом и повторить сопоставление."),
    "trim_blocked_by_policy_or_key_ambiguity": ("Нормализация ключа заблокирована", "Уточнить правило нормализации и проверить, не объединит ли оно разные строки."),
    "authoritative_match": ("Пропуск подтверждён источником", "Перенести подтверждённое значение в черновик и повторно проверить таблицы."),
    "missing_or_ambiguous_confirmation": ("Нет подтверждения по полному ключу", "Запросить запись для этого полного ключа. Запись другой смены или даты не подходит; пропуск пока сохранить."),
    "ambiguous_source_key": ("Несколько подтверждающих записей", "Уточнить, какая запись является достоверной. Даже одинаковые значения не разрешают автоматически выбирать одну запись."),
    "conflicting_existing_price": ("Значения в источниках расходятся", "Согласовать правильное значение с владельцем данных. Непустое значение пока сохранить."),
    "conflicting_existing_value": ("Значения в источниках расходятся", "Согласовать правильное значение с владельцем данных. Непустое значение пока сохранить."),
    "incomplete_target_key": ("Неполный ключ сопоставления", "Запросить отсутствующую часть ключа. Не подбирать запись только по оставшимся полям."),
    "duplicate_target_key": ("Ключ повторяется в целевой таблице", "Уточнить назначение повторяющихся строк до заполнения. Не удалять дубликаты без решения организатора."),
    "blocked_by_key_normalization": ("Заполнение зависит от исправления ключа", "Сначала разрешить неоднозначность ключа и повторить сопоставление. Пока не запрашивать новую запись и не заполнять значение."),
    "missing_authority": ("Не подтверждено правило переноса", "Согласовать первичный источник и правило сопоставления. До этого не переносить значения."),
    "invalid_source_value": ("Недопустимое значение в источнике", "Запросить исправление исходной записи по словарю данных. Не угадывать её значение."),
}


def recommendation(finding):
    title, action = REASONS.get(finding["reason"], ("Нужна проверка организатора", "Проверить исходные записи и согласовать дальнейшее действие."))
    return {"finding_id": finding["finding_id"], "title": title,
            "file": finding["file"], "line": finding["line"], "key": finding["key"],
            "reason": finding["reason"], "action": action,
            "decision": "draft_available" if finding["repairable"] else "organizer_required",
            "impact": "Сопоставление или заполнение этой строки пока не подтверждено.",
            "evidence": finding.get("evidence", []),
            "source": finding.get("source"), "source_rows": finding.get("source_rows", []),
            "before": finding.get("before"), "proposed": finding.get("after"),
            "source_value": finding.get("source_value"), "column": finding.get("column")}


def latest_reconciliation(run):
    """A single-table profile cannot establish or replace a paired check."""
    return next((t["result"] for t in reversed(run.trace)
                 if t["tool"] == "inspect_table" and t["result"].get("status") != "error"
                 and t["result"].get("reconciliation_checked")), None)


def structured_result(run, stop):
    latest = latest_reconciliation(run)
    current = bool(latest and latest["revision"] == run.revision)
    remaining = latest["findings"] if current else []
    truncated = bool(current and latest.get("findings_truncated"))
    baseline = next((t["result"] for t in reversed(run.trace) if t["tool"] == "run_baseline"
                     and t["result"].get("status") == "measured"), None)
    if stop != "model_finished":
        status = "partial" if run.trace else "failed"
    elif baseline and not run.profile:
        status = "checked"
    elif not current or truncated:
        status = "partial"
    else:
        status = "needs_input" if remaining else "checked"
    changes = [dict(change, file=r["file"], revision=r["revision"], source=change.get("source", r.get("source")),
                    evidence=r["evidence"])
               for r in run.repairs.values() for change in r["diff"]]
    drafts = {}
    for r in run.repairs.values():
        drafts[r["file"]] = r
    return {"status": status, "scope": "configured_csv_reconciliation" if run.profile else "declared_baseline" if baseline else "inspection_only",
            "baseline": baseline,
            "publication_ready": False, "reconciliation_current": current,
            "findings_truncated": truncated, "revision": run.revision,
            "changes": changes, "changed_cells": len(changes),
            "unresolved_count": len(remaining) if current else None,
            "recommendations": [recommendation(f) for f in remaining],
            "drafts": list(drafts.values()),
            "export_eligible": bool(current and not truncated and stop == "model_finished" and drafts),
            "limitations": [("Проверен объявленный baseline на отдельных обучающих и проверочных данных." if baseline and not run.profile
                             else "Проверка охватывает настроенное сопоставление CSV, а не готовность всего кейса к публикации."),
                            "Рекомендации основаны на результатах инструментов; решения организатора ещё не применены."]}
