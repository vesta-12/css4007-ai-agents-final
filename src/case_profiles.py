"""Application-owned review policies, never loaded from participant uploads.

Adding a CSV case requires an explicit mapping and evidence for its authority.
Unregistered cases remain available for read-only inspection.
"""
import copy

BOND_POLICY = {
    "trim_key": "Одна строка на пару bond_id и trade_date. bond_id — строковый идентификатор. Начальные и конечные пробелы в коде незначимы. После их удаления пара должна оставаться уникальной. Регистр и внутренние символы значимы.",
    "authority": "Реестр является первичным источником для last_trade_price. Выгрузка содержит не более одной записи на бумагу и дату — последнюю подтверждённую сделку по этой паре, вошедшую в выборку. Покрытие рынка неполное.",
    "fill_from_register": "trade_id — уникальный номер записи. bond_id и trade_date задают полный ключ сопоставления. trade_price — фактическая цена указанной сделки. Цену можно перенести в сводку при единственном совпадении по полному ключу. Котировка и запись за другую дату не подтверждают цену сделки за выбранный день.",
}

VOLUNTEER_POLICY = {
    "trim_key": "volunteer_id — строковый идентификатор. Внешние пробелы незначимы; ведущие нули, регистр и внутренние символы значимы. После удаления внешних пробелов пара volunteer_id и shift_id должна оставаться уникальной.",
    "authority": "checkins.csv — первичный источник подтверждённого участия attended. Реестр частичный: отсутствие записи не означает неучастие.",
    "fill_from_register": "Полный ключ сопоставления — volunteer_id и shift_id. Заполнить пустое attended можно только по единственной записи с тем же полным ключом. Допустимы значения 0 и 1. Непустые значения нельзя перезаписывать автоматически.",
}

PROFILES = {
    "bondscope": {
        "target": "daily_summary.csv", "source": "trade_register.csv",
        "key": ["bond_id", "trade_date"], "trim_column": "bond_id",
        "target_value": "last_trade_price", "source_value": "trade_price",
        "source_id": "trade_id", "policy_file": "data_dictionary.md",
        "policy": BOND_POLICY, "allowed_values": None,
        "conflict_reason": "conflicting_existing_price",
    },
    "volunteer_shifts": {
        "target": "assignments.csv", "source": "checkins.csv",
        "key": ["volunteer_id", "shift_id"], "trim_column": "volunteer_id",
        "target_value": "attended", "source_value": "attended",
        "source_id": "checkin_id", "policy_file": "data_dictionary.md",
        "policy": VOLUNTEER_POLICY, "allowed_values": ["0", "1"],
        "conflict_reason": "conflicting_existing_value",
    },
}


def reconciliation_profile(case_id):
    if case_id in PROFILES:
        return copy.deepcopy(PROFILES[case_id])
    import bondscope
    from reconciliation_config import load_profile
    return load_profile(bondscope.ROOT, case_id)

# More difficult development fixture; the same rules and engine must apply.
PROFILES["volunteer_complex"] = copy.deepcopy(PROFILES["volunteer_shifts"])
