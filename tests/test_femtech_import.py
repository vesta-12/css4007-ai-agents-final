import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from import_femtech import install, blocks


class FemtechImportTests(unittest.TestCase):
    def source(self, folder, tracked=False):
        p = Path(folder) / "sample.docx"
        extra = '<w:ins><w:r><w:t>revision</w:t></w:r></w:ins>' if tracked else ''
        with zipfile.ZipFile(p, 'w') as archive:
            archive.writestr('word/document.xml', '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
                '<w:p><w:r><w:t>Original paragraph</w:t></w:r></w:p>' + extra +
                '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>12:00</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Activity</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
                '<w:p><w:r><w:t>Приложение №1. Test rubric</w:t></w:r></w:p>'
                '<w:p><w:r><w:t>Score 100</w:t></w:r></w:p></w:body></w:document>')
        return p

    def test_order_original_and_provenance_are_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); source = self.source(tmp); before = source.read_bytes()
            manifest = install(source, root)
            self.assertEqual((root / '.private/imports/femtech_buildathon/original.docx').read_bytes(), before)
            self.assertEqual(manifest['original']['sha256'], hashlib.sha256(before).hexdigest())
            lines = (root / 'cases/femtech_buildathon/brief.md').read_text().splitlines()
            self.assertEqual(lines[0], 'Original paragraph')
            self.assertEqual(lines[2], '12:00 | Activity')
            for entry in manifest['source_map']:
                self.assertEqual(lines[entry['line'] - 1], entry['text'])
            self.assertIn('/cases/femtech_buildathon/', (root / '.gitignore').read_text())
            self.assertEqual(install(source, root), manifest)

    def test_independent_edits_are_not_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); source = self.source(tmp); install(source, root)
            view = root / 'cases/femtech_buildathon/brief.md'; view.write_text('user edit')
            with self.assertRaisesRegex(ValueError, 'Existing import differs'):
                install(source, root)
            self.assertEqual(view.read_text(), 'user edit')

    def test_tracked_changes_fail_before_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); source = self.source(tmp, tracked=True)
            with self.assertRaisesRegex(ValueError, 'tracked revisions'):
                install(source, root)
            self.assertFalse((root / 'cases').exists())
