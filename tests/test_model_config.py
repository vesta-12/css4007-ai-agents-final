import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from model_config import DEFAULT_MODEL, get_model, completion_options, set_env_model


class ModelConfigTests(unittest.TestCase):
    def test_default_and_explicit_override(self):
        for value in ("", "  "):
            with patch.dict(os.environ, {"LLM_MODEL": value}):
                self.assertEqual(get_model(), DEFAULT_MODEL)
        with patch.dict(os.environ, {"LLM_MODEL": " gpt-4.1-mini "}):
            self.assertEqual(get_model(), "gpt-4.1-mini")

    def test_reasoning_has_budget_without_changing_legacy_requests(self):
        self.assertGreater(completion_options(DEFAULT_MODEL, 6500)["max_completion_tokens"], 6500)
        self.assertEqual(completion_options(DEFAULT_MODEL)["reasoning_effort"], "medium")
        self.assertEqual(completion_options("gpt-4.1-mini", 2200), {"max_completion_tokens": 2200})

    def test_luna_chat_function_tools_use_supported_effort(self):
        self.assertEqual(completion_options(DEFAULT_MODEL, tools=True),
                         {"reasoning_effort": "none", "max_completion_tokens": 2200})
        self.assertEqual(completion_options("gpt-4.1-mini", tools=True),
                         {"max_completion_tokens": 2200})

    def test_document_comparison_uses_equal_effort_and_budget(self):
        self.assertEqual(completion_options("gpt-5.6-terra", 6500),
                         completion_options("gpt-5.6-luna", 6500))

    def test_environment_update_preserves_other_bytes_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            for before, after in [
                (b'# note\r\nLLM_API_KEY=fake-test-value\r\nexport LLM_MODEL="old"\r\nOTHER=1\r\n',
                 b'# note\r\nLLM_API_KEY=fake-test-value\r\nLLM_MODEL=gpt-5.6-luna\r\nOTHER=1\r\n'),
                (b'LLM_API_KEY=fake-test-value', b'LLM_API_KEY=fake-test-value\nLLM_MODEL=gpt-5.6-luna\n'),
            ]:
                path.write_bytes(before)
                set_env_model(path)
                self.assertEqual(path.read_bytes(), after)
                set_env_model(path)
                self.assertEqual(path.read_bytes(), after)
