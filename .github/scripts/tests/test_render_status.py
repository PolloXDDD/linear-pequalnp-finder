"""The public report must distinguish cursor updates from a verified discovery."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import render_status as report


class PublicReportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(temp.name)
        Path("README.md").write_text("# SAT\n\nTexto del autor.\n")
        self.state = Path("state")
        self.state.mkdir()
        self.fingerprint = "c" * 64
        self.args = ["--state-dir", "state", "--fingerprint", self.fingerprint,
                     "--repository", "owner/repo", "--checkpoint-commit", "a" * 40,
                     "--timestamp", "2026-12-11T01:12:00Z"]

    def write(self, file, data):
        (self.state / file).write_text(json.dumps(data))

    def candidate(self):
        self.write("found.json", {"schema": 1, "phase": 7, "index": 6,
                                  "bits": "00000", "checker_fuel": 10000,
                                  "decoded": "unverified text"})

    def test_cursor_updates_preserve_the_source_text_and_large_ordinal(self):
        self.write("cursor.json", {"phase": 42, "index": 123})
        self.write("explore.json", {"next": "10000000000000000000000001"})
        report.main(self.args)
        first = Path("README.md").read_text()
        self.assertIn("10000000000000000000000001", first)
        self.assertIn("sin certificado", first)
        self.assertIn("Texto del autor.", first)
        report.main(self.args)
        self.assertEqual(first, Path("README.md").read_text())

    def test_rejected_candidate_leaves_the_publication_untouched(self):
        self.candidate()
        before = Path("README.md").read_bytes()
        with patch.object(report, "replay", side_effect=ValueError("rechazado")):
            with self.assertRaisesRegex(ValueError, "rechazado"):
                report.main(self.args)
        self.assertFalse(Path("resultados").exists())
        self.assertEqual(before, Path("README.md").read_bytes())

    def test_archive_uses_data_returned_by_checker(self):
        self.candidate()
        with patch.object(report, "replay", return_value=("M", 17, "checked output")) as verify, \
                patch.object(report.subprocess, "check_output", return_value="b" * 40):
            report.main(self.args)
        verify.assert_called_once_with("00000", 10000)
        archive = Path("resultados") / self.fingerprint / "found.json"
        record = json.loads(archive.read_text())
        self.assertEqual((record["machine"], record["constant"], record["decoded"]),
                         ("M", 17, "checked output"))
        self.assertIn(archive.as_posix(), Path("README.md").read_text())
