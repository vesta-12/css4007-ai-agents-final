"""Format/retention tests use invented fixtures, never restricted ticket text."""
import gzip
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from import_decentrathon import dataset_profile, protect_local_data, safe_directory


class ImportTests(unittest.TestCase):
    def test_full_scan_gzip_and_jsonl_match_and_exclude_message_text(self):
        rows = [{"ticket_id": "a", "reporter_hash": "user", "kind": "report",
                 "lang": "ru", "messages": [{"role": "player", "text": "PRIVATE TEXT"}], "category": None},
                {"ticket_id": "a", "reporter_hash": "user", "kind": "report",
                 "lang": "ru", "messages": [{"role": "admin", "text": "ANSWER"}], "priority": "p1"}]
        raw = "\n".join(json.dumps(r) for r in rows) + "\nnot JSON\n[]\n"
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "tickets.jsonl"
            path.write_text(raw)
            zipped = Path(temp) / "tickets.jsonl.gz"
            with gzip.open(zipped, "wt", encoding="utf-8") as f:
                f.write(raw)
            a, ids_a = dataset_profile(path)
            b, ids_b = dataset_profile(zipped)
            a.pop("source_sha256"); b.pop("source_sha256")
            self.assertEqual(a, b)
            self.assertEqual(ids_a, ids_b)
            self.assertEqual(a["records"], 2)
            self.assertEqual(a["invalid_json_lines"], [3])
            self.assertEqual(a["non_object_lines"], [4])
            self.assertEqual(a["duplicate_ticket_ids"], 1)
            self.assertEqual(a["category_present"], 1)
            self.assertEqual(a["category_nonempty"], 0)
            self.assertEqual(a["priority_nonempty"], 1)
            self.assertEqual(a["fields"]["ticket_id"], 2)
            self.assertNotIn("PRIVATE TEXT", json.dumps(a))
            self.assertNotIn("ANSWER", json.dumps(a))

    def test_git_exclusions_precede_import_and_tracked_data_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            protect_local_data(root)
            for path in ("cases/decentrathon_support/file.md", ".private/imports/decentrathon_support/x.jsonl",
                         ".private/evaluation/decentrathon_support/reference.json"):
                subprocess.run(["git", "check-ignore", "-q", path], cwd=root, check=True)
            f = root / "cases/decentrathon_support/file.md"
            f.parent.mkdir(parents=True); f.write_text("invented fixture")
            subprocess.run(["git", "add", "-f", str(f)], cwd=root, check=True)
            with self.assertRaisesRegex(ValueError, "already tracked"):
                protect_local_data(root)

    def test_destination_symlink_is_not_followed(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            (root / "elsewhere").mkdir()
            (root / "cases").symlink_to(root / "elsewhere")
            with self.assertRaises(ValueError):
                safe_directory(root, "cases/decentrathon_support")


if __name__ == "__main__":
    unittest.main()
