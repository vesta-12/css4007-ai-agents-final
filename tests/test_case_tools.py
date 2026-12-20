import csv
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import bondscope
from case_tools import CaseRun, read_table, table_bytes
from review_agent import dispatch, run_agent, tools_for, tools_for_turn


class CaseToolsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        shutil.copytree(ROOT / "cases", self.root / "cases")
        self.patcher = patch.object(bondscope, "ROOT", self.root)
        self.patcher.start()

    def tearDown(self):
        self.patcher.stop()
        self.temp.cleanup()

    def edit(self, name, change, case="bondscope"):
        p = self.root / "cases" / case / name
        table = read_table(p.read_bytes())
        change(table["rows"])
        p.write_bytes(table_bytes(table))

    def inspect(self, run):
        return run.inspect_table(["daily_summary.csv", "trade_register.csv"], ["bond_id", "trade_date"])

    def repair_all(self, run):
        for _ in range(4):
            report = self.inspect(run)
            ready = [f for f in report["findings"] if f["repairable"]]
            if not ready:
                return report
            f = ready[0]
            run.repair_table(f["finding_id"], f["rule"])
        self.fail("Unexpected repair loop")

    def test_exact_repairs_and_immutable_sources(self):
        run = CaseRun("bondscope")
        remaining = self.repair_all(run)
        expected = read_table((ROOT / "evaluation/bondscope/expected_daily_summary.csv").read_bytes())
        self.assertEqual(run.table("daily_summary.csv")["rows"], expected["rows"])
        self.assertEqual(run.revision, 2)
        self.assertEqual(len(remaining["findings"]), 1)
        self.assertEqual(remaining["findings"][0]["key"]["bond_id"], "B023")
        for name, raw in run.raw.items():
            self.assertEqual((run.folder / name).read_bytes(), raw)
        for repair in run.repairs.values():
            self.assertTrue(repair["verified"])
            self.assertFalse(repair["export_approved"])
            self.assertEqual(len(repair["diff"]), 1)
            self.assertTrue((self.root / repair["path"]).is_file())

    def test_full_key_profile(self):
        result = self.inspect(CaseRun("bondscope"))
        self.assertEqual(result["profiles"][0]["rows"], 18)
        self.assertEqual(result["profiles"][0]["missing"]["last_trade_price"], 2)
        self.assertEqual(result["coverage"]["left_unmatched_count"], 2)

    def test_key_collision_blocks_trim(self):
        self.edit("daily_summary.csv", lambda rows: rows.append(dict(rows[15], bond_id="B017")))
        findings = self.inspect(CaseRun("bondscope"))["findings"]
        self.assertFalse(next(f for f in findings if f.get("rule") == "trim_key")["repairable"])

    def test_ambiguous_source_blocks_repair(self):
        self.edit("trade_register.csv", lambda rows: rows.append(dict(rows[15], trade_id="duplicate")))
        self.assertFalse(any(f["repairable"] for f in self.inspect(CaseRun("bondscope"))["findings"]))

    def test_leading_zeros_preserved(self):
        self.edit("daily_summary.csv", lambda rows: rows[15].update(bond_id="0017 "))
        self.edit("trade_register.csv", lambda rows: rows[15].update(bond_id="0017"))
        run = CaseRun("bondscope")
        self.repair_all(run)
        self.assertEqual(run.table("daily_summary.csv")["rows"][15]["bond_id"], "0017")

    def test_authority_required_for_fill(self):
        p = self.root / "cases/bondscope/data_dictionary.md"
        p.write_text(p.read_text().replace("Реестр является первичным", "Реестр не является первичным"))
        run = CaseRun("bondscope")
        self.repair_all(run)
        self.assertEqual(run.revision, 1)
        self.assertEqual(run.table("daily_summary.csv")["rows"][15]["last_trade_price"], "")

    def test_changed_source_and_missing_register(self):
        run = CaseRun("bondscope")
        f = next(f for f in self.inspect(run)["findings"] if f["repairable"])
        (run.folder / "trade_register.csv").unlink()
        with self.assertRaises(ValueError):
            run.repair_table(f["finding_id"], f["rule"])
        with self.assertRaises(ValueError):
            self.inspect(CaseRun("bondscope"))
        self.assertEqual(run.revision, 0)

    def test_idempotence_and_stale_findings(self):
        run = CaseRun("bondscope")
        findings = self.inspect(run)["findings"]
        f = next(f for f in findings if f["repairable"])
        old = next(f for f in findings if f["key"]["bond_id"] == "B023")
        a = run.repair_table(f["finding_id"], f["rule"])
        b = run.repair_table(f["finding_id"], f["rule"])
        self.assertEqual(a["sha256"], b["sha256"])
        self.assertEqual(run.revision, 1)
        with self.assertRaises(ValueError):
            run.repair_table(old["finding_id"], old["rule"])

    def test_baseline_and_no_validation_leakage(self):
        result = CaseRun("attendance_demo").run_baseline("train.csv", "validation.csv", "attended", "accuracy")
        self.assertEqual((result["prediction"], result["correct"], result["accuracy"]), ("0", 3, .75))
        self.edit("validation.csv", lambda rows: [r.update(attended="1") for r in rows], "attendance_demo")
        result = CaseRun("attendance_demo").run_baseline("train.csv", "validation.csv", "attended", "accuracy")
        self.assertEqual((result["prediction"], result["accuracy"]), ("0", 0))

    def test_baseline_rejects_overlap_invalid_labels_and_roles(self):
        for variant in ("overlap", "label", "role"):
            shutil.copytree(ROOT / "cases/attendance_demo", self.root / "cases/attendance_demo", dirs_exist_ok=True)
            if variant == "overlap":
                self.edit("validation.csv", lambda rows: rows[0].update(participant_id="001"), "attendance_demo")
            elif variant == "label":
                self.edit("validation.csv", lambda rows: rows[0].update(attended="yes"), "attendance_demo")
            train = "validation.csv" if variant == "role" else "train.csv"
            with self.subTest(variant=variant), self.assertRaises(ValueError):
                CaseRun("attendance_demo").run_baseline(train, "validation.csv", "attended", "accuracy")

    def test_malformed_csv(self):
        for raw in (b"a,a\n1,2\n", b"a,b\n1\n", b'a,b\n1,"oops'):
            with self.subTest(raw=raw), self.assertRaises((ValueError, csv.Error)):
                read_table(raw)

    def test_permissions(self):
        run = CaseRun("bondscope")
        bad = [
            ("delete_file", {"case_id": "bondscope"}),
            ("list_materials", {"case_id": "attendance_demo"}),
            ("list_materials", {"case_id": "bondscope", "extra": True}),
            ("inspect_table", {"case_id": "bondscope", "table_ids": ["../../.env"], "key": None}),
            ("inspect_table", {"case_id": "bondscope", "table_ids": ["daily_summary.csv"], "key": "bond_id"}),
            ("repair_table", {"case_id": "bondscope", "finding_id": "invented", "rule": "trim_key"}),
            ("find_evidence", {"case_id": "bondscope", "file_id": "../.env", "query": ""}),
        ]
        for name, args in bad:
            with self.subTest(name=name), self.assertRaises(ValueError):
                dispatch(run, name, args)
        self.assertFalse((self.root / ".private").exists())

    def test_symlinks_excluded_and_draft_escape_blocked(self):
        secret = self.root / "secret.csv"
        secret.write_text("secret\n")
        (self.root / "cases/bondscope/link.csv").symlink_to(secret)
        run = CaseRun("bondscope")
        self.assertNotIn("link.csv", run.raw)
        (self.root / ".private").symlink_to(self.root / "cases")
        f = next(f for f in self.inspect(run)["findings"] if f["repairable"])
        with self.assertRaises(ValueError):
            run.repair_table(f["finding_id"], f["rule"])

    def test_no_unsupported_or_unresolved_repairs(self):
        run = CaseRun("bondscope")
        f = next(f for f in self.inspect(run)["findings"] if f["key"]["bond_id"] == "B023")
        with self.assertRaises(ValueError):
            run.repair_table(f["finding_id"], f["rule"])

    def test_conflicting_existing_price(self):
        self.edit("daily_summary.csv", lambda rows: rows[0].update(last_trade_price="99"))
        self.assertIn("conflicting_existing_price", [f["reason"] for f in self.inspect(CaseRun("bondscope"))["findings"]])


def tool_response(name, args):
    call = SimpleNamespace(id="call", function=SimpleNamespace(name=name, arguments=json.dumps(args)))
    message = Mock(tool_calls=[call], refusal=None)
    message.model_dump.return_value = {"role": "assistant", "tool_calls": [
        {"id": "call", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}
    return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason="tool_calls")])


class AgentTests(unittest.TestCase):
    setUp = CaseToolsTests.setUp
    tearDown = CaseToolsTests.tearDown

    def test_tool_limit_and_repeated_failure(self):
        client = Mock()
        client.chat.completions.create.return_value = tool_response("list_materials", {"case_id": "bondscope"})
        report = run_agent(client, "mock", "bondscope", "List", max_calls=1)
        self.assertEqual((report["stop_reason"], report["tool_calls"]), ("tool_limit", 1))
        client.chat.completions.create.return_value = tool_response("delete_file", {"case_id": "bondscope"})
        report = run_agent(client, "mock", "bondscope", "Review")
        self.assertEqual((report["stop_reason"], report["tool_calls"]), ("repeated_tool_failure", 2))

    def test_invalid_final_reference(self):
        client = Mock()
        final = SimpleNamespace(tool_calls=None, refusal=None, content='{"summary":"Done","result_steps":[999]}')
        client.chat.completions.create.side_effect = [
            tool_response("list_materials", {"case_id": "bondscope"}),
            SimpleNamespace(choices=[SimpleNamespace(message=final, finish_reason="stop")]),
            SimpleNamespace(choices=[SimpleNamespace(message=final, finish_reason="stop")]),
        ]
        self.assertEqual(run_agent(client, "mock", "bondscope", "List")["stop_reason"], "invalid_model_output")

    def test_only_offer_repair_after_authorized_reconciliation(self):
        run = CaseRun("bondscope")

        def offered(allowed):
            return {t["function"]["name"] for t in tools_for_turn(run, allowed)}

        self.assertNotIn("repair_table", offered(True))
        checked = run.inspect_table(["daily_summary.csv", "trade_register.csv"], ["bond_id", "trade_date"])
        run.trace.append({"tool": "inspect_table", "result": checked})
        self.assertNotIn("repair_table", offered(False))
        self.assertIn("repair_table", offered(True))
        finding = next(f for f in checked["findings"] if f["repairable"])
        run.repair_table(finding["finding_id"], finding["rule"])
        self.assertNotIn("repair_table", offered(True))
        self.assertIn("inspect_table", offered(True))

    def test_reject_non_boolean_permission_before_model_call(self):
        client = Mock()
        for invalid in ("false", 1, None):
            with self.subTest(permission=invalid), self.assertRaises(ValueError):
                run_agent(client, "mock", "bondscope", "Review", allow_repairs=invalid)
        client.chat.completions.create.assert_not_called()

    def inspect_then_finish(self, *tables):
        client = Mock()
        final = SimpleNamespace(tool_calls=None, refusal=None, content='{"summary":"Checked","result_steps":[1]}')
        client.chat.completions.create.side_effect = [
            *(tool_response("inspect_table", {"case_id": "bondscope", "table_ids": names,
                                              "key": ["bond_id", "trade_date"]}) for names in tables),
            SimpleNamespace(choices=[SimpleNamespace(message=final, finish_reason="stop")]),
        ]
        result = run_agent(client, "mock", "bondscope", "Inspect only")
        self.assertEqual(result["stop_reason"], "model_finished")
        return result

    def test_single_table_profile_does_not_confirm_reconciliation(self):
        result = self.inspect_then_finish(["daily_summary.csv"])
        self.assertEqual(result["outcome"]["status"], "partial")
        self.assertFalse(result["latest_table_check_current"])
        self.assertIsNone(result["remaining_findings"])

    def test_later_profile_preserves_confirmed_open_findings(self):
        result = self.inspect_then_finish(["daily_summary.csv", "trade_register.csv"], ["daily_summary.csv"])
        self.assertTrue(result["latest_table_check_current"])
        self.assertGreater(result["outcome"]["unresolved_count"], 0)
        self.assertEqual(result["remaining_findings"], result["trace"][0]["result"]["findings"])

    def test_read_only_run_rejects_repairs(self):
        client = Mock()
        client.chat.completions.create.return_value = tool_response(
            "repair_table", {"case_id": "bondscope", "finding_id": "invented", "rule": "trim_key"})
        result = run_agent(client, "mock", "bondscope", "Inspect only")
        self.assertEqual(result["revision"], 0)
        self.assertIn("read-only", result["trace"][0]["result"]["error"])

    def test_model_cannot_finish_with_repairable_findings(self):
        client = Mock()
        final = SimpleNamespace(tool_calls=None, refusal=None, content='{"summary":"Done","result_steps":[1]}')
        done = SimpleNamespace(choices=[SimpleNamespace(message=final, finish_reason="stop")])
        client.chat.completions.create.side_effect = [
            tool_response("inspect_table", {"case_id": "bondscope",
                "table_ids": ["daily_summary.csv", "trade_register.csv"], "key": ["bond_id", "trade_date"]}),
            done, done,
        ]
        result = run_agent(client, "mock", "bondscope", "Inspect and repair", allow_repairs=True)
        self.assertEqual(result["stop_reason"], "invalid_model_output")
        self.assertIn("Repairable findings remain", result["error"])

    def test_five_tools(self):
        self.assertEqual(len(tools_for("bondscope")), 5)


if __name__ == "__main__":
    unittest.main()
