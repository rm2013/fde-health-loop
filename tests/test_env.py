"""Tests for .env loading into the model configuration."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from healthloop.llm import load_dotenv


class DotenvTests(unittest.TestCase):
    def _write(self, text: str) -> Path:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / ".env"
        path.write_text(text)
        return path

    def test_parses_pairs_and_skips_comments(self):
        path = self._write(
            "# comment\n"
            "\n"
            "MODEL_NAME=from-dotenv\n"
            "export MODEL_API_KEY='secret key'\n"
            'MODEL_BASE_URL="https://x.test/v1"\n'
            "not-a-pair\n"
        )
        with mock.patch.dict(os.environ, {}, clear=True):
            loaded = load_dotenv(path)
            self.assertEqual(loaded["MODEL_NAME"], "from-dotenv")
            self.assertEqual(os.environ["MODEL_API_KEY"], "secret key")
            self.assertEqual(os.environ["MODEL_BASE_URL"], "https://x.test/v1")
            self.assertNotIn("not-a-pair", os.environ)

    def test_real_environment_wins(self):
        path = self._write("MODEL_NAME=from-dotenv\n")
        with mock.patch.dict(os.environ, {"MODEL_NAME": "from-shell"}, clear=True):
            load_dotenv(path)
            self.assertEqual(os.environ["MODEL_NAME"], "from-shell")

    def test_override_replaces_real_environment(self):
        path = self._write("MODEL_NAME=from-dotenv\n")
        with mock.patch.dict(os.environ, {"MODEL_NAME": "from-shell"}, clear=True):
            load_dotenv(path, override=True)
            self.assertEqual(os.environ["MODEL_NAME"], "from-dotenv")

    def test_missing_file_is_not_an_error(self):
        self.assertEqual(load_dotenv("/nonexistent/path/.env"), {})


if __name__ == "__main__":
    unittest.main()
