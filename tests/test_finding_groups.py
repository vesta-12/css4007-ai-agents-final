"""Same root cause, different evidence: preserve raw observations and decisions."""
from copy import deepcopy
import unittest

from case_overview import build_overview


def doc(title, text, *refs, status="contradiction", pending=False):
    return dict(requirement=title, analysis=text, evidence=list(refs), status=status,
                semantic_status="unresolved" if pending else "model_reviewed")


def ref(file, line, quote=""):
    return dict(file=file, line=line, quote=quote)


def overview(checks, rows=(), spread=None):
    records = [dict(mode="documents", run_id="docs", state="finished", sources_current=True,
                    result=dict(outcome=dict(status="needs_input", document_checks=checks)))]
    if rows:
        records.append(dict(mode="tables", run_id="csv", state="finished", sources_current=True,
                            result=dict(outcome=dict(status="needs_input", recommendations=rows,
                                                    unresolved_count=len(rows)))))
    if spread:
        records.append(dict(mode="spread", run_id="spread", state="finished", sources_current=True,
                            result=dict(outcome=dict(status="needs_input", report_status="confirmed", evidence=[spread]))))
    before = deepcopy(records)
    result = build_overview("demo", records, dict(tables=bool(rows), spread=bool(spread)))
    assert before == records
    return result


class GroupingTests(unittest.TestCase):
    def test_domain_with_several_rows_keeps_affected_target_and_source(self):
        issue = doc("Допустимые значения qty и actual", "Оба значения вне диапазона",
                    ref("rules.md", 4), ref("source.csv", 9), ref("target.csv", 12))
        rows = [dict(reason="invalid_source_value", file="target.csv", line=8, column="qty",
                     source=dict(file="source.csv", line=9, column="actual")),
                dict(reason="invalid_target_value", file="target.csv", line=12, column="qty")]
        result = overview([issue], rows)
        self.assertEqual(result["counts"]["problems"], 1)
        group, = result["findings"]
        self.assertEqual([(m["run_id"], m["index"]) for m in group["members"]],
                         [("docs", 0), ("csv", 0), ("csv", 1)])
        self.assertEqual([(r["file"], r["line"]) for r in group["evidence"]],
                         [("rules.md", 4), ("source.csv", 9), ("target.csv", 12), ("target.csv", 8)])

    def test_distinct_fields_keys_and_reasons_are_not_hidden(self):
        date = doc("trade_date", "Неверная календарная дата", ref("data.csv", 8))
        rows = [dict(title="Ошибка", file="data.csv", line=line, column=col, reason=why)
                for line, col, why in [(8, "trade_date", "invalid_date"), (9, "trade_date", "invalid_date"),
                                       (8, "settlement_date", "invalid_date"), (8, "total", "invalid_target_value")]]
        rows += [dict(reason="duplicate_target_key", key={"code": "001", "day": day}, file="data.csv", line=line)
                 for day, line in [("A", 2), ("B", 3), ("A", 4), ("B", 5)]]
        result = overview([date], rows)
        self.assertEqual([len(f["members"]) for f in result["findings"]], [2, 1, 1, 1, 2, 2])
        self.assertEqual([r["line"] for r in result["findings"][-1]["evidence"]], [3, 5])

    def test_pending_and_separate_decisions_survive_identical_citations(self):
        refs = [ref("brief.md", 1), ref("rubric.md", 5)]
        a = doc("Срок", "Срок отличается.", *refs)
        b = doc("Срок", "Срок отличается", *reversed(refs))
        c = doc("Срок", "Срок отличается", *refs, pending=True)
        d = doc("Часовой пояс", "Часовой пояс не указан", *refs)
        result = overview([a, b, c, d])
        self.assertEqual([len(f["members"]) for f in result["findings"]], [2, 1, 1])
        self.assertEqual(result["pending_review_count"], 1)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["metrics"]["problems"]["value"], 2)
        self.assertNotIn("Срок", result["findings"][1]["title"])

    def test_confirmed_spread_requires_the_same_rubric_line_and_issue(self):
        rule = ref("rubric.md", 7, "Расчёт спреда")
        issue = doc("Расчёт спреда", "Нет снимков котировок", rule, status="missing_input")
        score = doc("Баллы за спред", "Баллы расходятся", rule)
        result = overview([issue, score], spread=rule)
        self.assertEqual([len(f["members"]) for f in result["findings"]], [2, 1])
        self.assertEqual(result["counts"]["missing_inputs"], 1)
        self.assertEqual(len(overview([issue], spread=ref("rubric.md", 8, "Спред"))["findings"]), 2)
