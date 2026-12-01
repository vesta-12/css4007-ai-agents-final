"""Verify progress state and mandatory/optional choices without a model or browser."""
import subprocess
import unittest
from pathlib import Path

class FrontendTests(unittest.TestCase):
    def test_progress_and_mapping_choices(self):
        root=Path(__file__).resolve().parents[1]
        subprocess.run(['node',str(root/'tests/frontend_ui.cjs')],cwd=root,check=True,capture_output=True,text=True)
