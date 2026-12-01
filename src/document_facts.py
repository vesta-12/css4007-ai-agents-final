"""Small source-grounded calculations; observations are not automatic defects."""
import re


def document_facts(passages):
    schedules, brackets, placeholders, totals = {}, [], [], []
    current_schedule = {}
    active = {}
    for ref, item in passages.items():
        text, file = item["quote"], item["file"]
        for match in re.finditer(r"\[([^\]\n]+)\](?!\()", text):
            literal = match.group(1).strip()
            if re.fullmatch(r"\d+(?:[.,]\d+)?", literal):
                brackets.append({"literal": match.group(0), "numeric_value": float(literal.replace(",", ".")), "source": ref})
            elif literal.casefold() in {"дата", "время", "date", "time", "tbd"}:
                placeholders.append({"literal": match.group(0), "source": ref})
        match = re.match(r"^\s*\|?\s*(\d{1,2}):(\d{2})\s*[–—-]\s*(\d{1,2}):(\d{2})\s*\|\s*(.+?)\s*\|?\s*$", text)
        if match:
            h1, m1, h2, m2 = map(int, match.groups()[:4])
            start, end = 60 * h1 + m1, 60 * h2 + m2
            if h1 < 24 and h2 < 24 and m1 < 60 and m2 < 60 and start < end:
                group = current_schedule.setdefault(file, ref)
                schedules.setdefault((file, group), []).append({"label": match.group(5), "start_minute": start,
                    "end_minute": end, "duration_minutes": end - start, "source": ref})
        else:
            current_schedule.pop(file, None)
        row_text = text.strip()
        if row_text.startswith('|') and row_text.endswith('|'):
            row_text = row_text[1:-1]
        cells = [c.strip() for c in row_text.split('|')]
        if len(cells) == 3 and cells[0] in {"№", "No", "#"} and cells[-1].casefold() in {"баллы", "points", "score"}:
            active[file] = {"rows": [], "header": ref}
        elif file in active:
            if len(cells) == 3 and cells[0].isdigit() and cells[-1].isdigit():
                active[file]["rows"].append((int(cells[-1]), ref))
            elif len(cells) == 3 and cells[1].casefold() in {"итого", "total"} and cells[-1].isdigit():
                rows = active.pop(file)["rows"]
                totals.append({"sum": sum(value for value, _ in rows), "stated_total": int(cells[-1]),
                               "sources": [r for _, r in rows] + [ref]})
            elif '|' not in text:
                active.pop(file, None)
    overlaps = []
    for entries in schedules.values():
        for i, a in enumerate(entries):
            for b in entries[i + 1:]:
                minutes = min(a["end_minute"], b["end_minute"]) - max(a["start_minute"], b["start_minute"])
                if minutes > 0:
                    overlaps.append({"first": a["label"], "second": b["label"], "minutes": minutes,
                                     "sources": [a["source"], b["source"]]})
    return {"scope": "Mechanical observations over supplied lines, not findings. Overlaps assume same-day rows within one contiguous table; check day/context and intentional parallelism. Numeric brackets contain a known value, even if editorial approval is unclear. Each list is capped at 100.",
            "truncated": any(len(items) > 100 for items in (overlaps, brackets, placeholders, totals)) or sum(map(len, schedules.values())) > 100,
            "schedule_intervals": [e for entries in schedules.values() for e in entries][:100],
            "overlaps": overlaps[:100], "numeric_brackets": brackets[:100], "unresolved_placeholders": placeholders[:100],
            "score_totals": totals[:100]}
