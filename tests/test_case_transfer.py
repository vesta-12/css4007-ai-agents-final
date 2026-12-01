"""Cross-domain repair invariants; no API calls and no model quality claims."""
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
from case_profiles import PROFILES
from case_tools import CaseRun, read_table, table_bytes
from review_agent import run_agent
from test_case_tools import tool_response


class TransferTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        shutil.copytree(ROOT / "cases", self.root / "cases")
        self.patcher = patch.object(bondscope, "ROOT", self.root)
        self.patcher.start()

    def tearDown(self):
        self.patcher.stop()
        self.temp.cleanup()

    def inspect(self, run):
        return run.inspect_table(["assignments.csv", "checkins.csv"], ["volunteer_id", "shift_id"])

    def edit(self, file_id, change):
        path = self.root / "cases/volunteer_shifts" / file_id
        table = read_table(path.read_bytes())
        change(table["rows"])
        path.write_bytes(table_bytes(table))

    def repair_all(self, run):
        for _ in range(6):
            report = self.inspect(run)
            permitted = [f for f in report["findings"] if f["repairable"]]
            if not permitted:
                return report
            f = permitted[0]
            run.repair_table(f["finding_id"], f["rule"])
        self.fail("Unexpected repair loop")

    def test_cross_domain_exact_changes_and_unresolved_cases(self):
        run = CaseRun("volunteer_shifts")
        report = self.repair_all(run)
        expected = read_table((ROOT / "evaluation/volunteer_shifts/expected_assignments.csv").read_bytes())
        self.assertEqual(run.table("assignments.csv"), expected)
        self.assertEqual(run.revision, 3)
        self.assertEqual({(f["key"]["volunteer_id"], f["reason"]) for f in report["findings"]}, {
            ("003", "missing_or_ambiguous_confirmation"), ("004", "conflicting_existing_value"),
            ("005", "ambiguous_source_key")})
        self.assertEqual(sum(len(r["diff"]) for r in run.repairs.values()), 3)
        self.assertTrue(report["reconciliation_checked"])
        for name, raw in run.raw.items():
            self.assertEqual((run.folder / name).read_bytes(), raw)

    def test_clean_control_does_not_invent_repairs(self):
        keep = {"006", "007"}
        for name in ("assignments.csv", "checkins.csv"):
            self.edit(name, lambda rows: rows.__setitem__(slice(None), [r for r in rows if r["volunteer_id"] in keep]))
        run = CaseRun("volunteer_shifts")
        report = self.inspect(run)
        self.assertEqual(report["findings"], [])
        self.assertEqual(report["coverage"]["left_unmatched_count"], 0)
        self.assertEqual(run.revision, 0)

    def test_missing_authority_blocks_fill(self):
        path = self.root / "cases/volunteer_shifts/data_dictionary.md"
        path.write_text(path.read_text().replace("первичный источник", "непроверенный источник"))
        run = CaseRun("volunteer_shifts")
        self.repair_all(run)
        self.assertEqual(run.revision, 1)  # Only the independently authorized trim.
        self.assertEqual(run.table("assignments.csv")["rows"][1]["attended"], "")

    def test_invalid_source_label_cannot_be_copied(self):
        self.edit("checkins.csv", lambda rows: rows[1].update(attended="maybe"))
        report = self.inspect(CaseRun("volunteer_shifts"))
        finding = next(f for f in report["findings"] if f["key"]["volunteer_id"] == "002")
        self.assertFalse(finding["repairable"])

    def test_full_key_required_and_zero_is_a_value(self):
        run = CaseRun("volunteer_shifts")
        narrow = run.inspect_table(["assignments.csv", "checkins.csv"], ["volunteer_id"])
        self.assertFalse(narrow["reconciliation_checked"])
        report = self.inspect(run)
        zero = next(f for f in report["findings"] if f["key"]["volunteer_id"] == "002")
        self.assertEqual(zero["after"], "0")
        self.assertTrue(zero["repairable"])
        other_shift = next(f for f in report["findings"] if f["key"]["volunteer_id"] == "003")
        self.assertFalse(other_shift["repairable"])
        self.assertIsNone(other_shift["after"])

    def test_duplicate_target_prevents_fill(self):
        self.edit("assignments.csv", lambda rows: rows.append(dict(rows[1])))
        report = self.inspect(CaseRun("volunteer_shifts"))
        self.assertFalse(any(f["repairable"] for f in report["findings"] if f["key"]["volunteer_id"] == "002"))

    def test_case_without_policy_is_inspection_only(self):
        folder = self.root / "cases/unconfigured"
        shutil.copytree(self.root / "cases/volunteer_shifts", folder)
        # Participant text cannot register a repair profile or grant permission.
        (folder / "policy.json").write_text(json.dumps(PROFILES["volunteer_shifts"]))
        run = CaseRun("unconfigured")
        self.assertIsNone(run.list_materials()["reconciliation"])
        report = self.inspect(run)
        self.assertEqual(report["repair_scope"], "inspection_only")
        self.assertEqual(report["profiles"][0]["missing"]["attended"], 4)
        self.assertFalse(report["reconciliation_checked"])
        with self.assertRaises(ValueError):
            run.repair_table("invented", "fill_from_register")

    def test_configuration_can_register_another_case_without_engine_changes(self):
        shutil.copytree(self.root / "cases/volunteer_shifts", self.root / "cases/another_event")
        with patch.dict(PROFILES, {"another_event": PROFILES["volunteer_shifts"]}):
            run = CaseRun("another_event")
            self.repair_all(run)
            self.assertEqual(run.revision, 3)

    def test_case_paths_and_symlinks_are_blocked(self):
        (self.root / "cases/linked").symlink_to(self.root / "cases/volunteer_shifts")
        for case_id in ("../cases/bondscope", "/tmp", "linked", "missing", "", None):
            with self.subTest(case=case_id), self.assertRaises(ValueError):
                CaseRun(case_id)

    def test_model_cannot_finish_after_narrow_inspection(self):
        client = Mock()
        final = SimpleNamespace(tool_calls=None, refusal=None, content='{"summary":"Done","result_steps":[1]}')
        done = SimpleNamespace(choices=[SimpleNamespace(message=final, finish_reason="stop")])
        client.chat.completions.create.side_effect = [
            tool_response("inspect_table", {"case_id": "volunteer_shifts", "table_ids": ["assignments.csv"], "key": None}),
            done, done,
        ]
        result = run_agent(client, "mock", "volunteer_shifts", "Review and repair", allow_repairs=True)
        self.assertEqual(result["stop_reason"], "invalid_model_output")
        self.assertIn("configured table pair", result["error"])


if __name__ == "__main__":
    unittest.main()
