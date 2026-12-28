import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import search


def index_of(bits):
    return int("1" + bits, 2) - 1


def bf_bits(commands):
    return "1" + "".join(format(search.ALPHABET.index(cmd), "03b") for cmd in commands)


class GenerationTests(unittest.TestCase):
    def test_shortlex_and_literal(self):
        self.assertEqual([search.program_bits(i) for i in range(6)],
                         ["", "0", "1", "00", "01", "10"])
        for bits in ["", "1", "0001"]:
            cursor = search.Cursor(index=index_of("0" + bits))
            self.assertEqual(search.generate(cursor, 10, None, lambda vm: None),
                             (bits, 10 - len(bits), False))

    def test_generator_computes_bits_and_resumes_from_json(self):
        # Loops, the negative tape half, and empty-input semantics all matter.
        program = "<+++[>+<-]>.,."
        code = bf_bits(program)
        compiled, jumps = search.compile_generator(code[1:])
        vm = search.Execution()
        vm.advance(compiled, jumps, 9)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "vm.json"
            search.write_json(path, search.snapshot(vm))
            saved = json.loads(path.read_text())
        self.assertEqual(search.Execution.restore(saved).cells.get(-1), vm.cells.get(-1))
        cursor = search.Cursor(index=index_of(code), execution=saved)
        resumed = search.generate(cursor, 100, None, lambda vm: None)
        fresh = search.generate(search.Cursor(index=index_of(code)), 100, None, lambda vm: None)
        self.assertEqual(resumed, fresh)
        self.assertEqual(resumed[0], "10")
        self.assertGreater(resumed[1], 0)

    def test_infinite_generator_and_malformed_brackets(self):
        for commands in ["+[]", "[", "]"]:
            cursor = search.Cursor(index=index_of(bf_bits(commands)))
            self.assertEqual(search.generate(cursor, 100, None, lambda vm: None),
                             (None, 0, False))

    def test_deadline_suspends_generator_without_resetting_progress(self):
        cur = search.Cursor(index=index_of(bf_bits("+[]")))
        with patch.object(search, "VM_CHUNK", 5):
            for spent in [5, 10]:
                self.assertTrue(search.generate(cur, 100, 0, lambda vm: None)[2])
                self.assertEqual(cur.execution["spent"], spent)


class PersistenceTests(unittest.TestCase):
    @patch("search.may_be_candidate", return_value=False)
    def test_multiple_batches_match_single_batch(self, _shape):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            a, b = Path(a), Path(b)
            search.search(a, 120, None)
            search.search(a, 80, None)
            search.search(b, 200, None)
            self.assertEqual((a / "cursor.json").read_bytes(), (b / "cursor.json").read_bytes())
            self.assertFalse((a / "found.json").exists())

    @patch("search.may_be_candidate", return_value=True)
    def test_interrupted_kernel_retries_and_releases_cursor(self, _shape):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            state = directory / "cursor.json"
            search.write_json(state, search.snapshot(search.Cursor(phase=3, index=1)))
            with patch("search.verify", side_effect=subprocess.TimeoutExpired("checkcert", 1)):
                search.search(directory, 1, None)
                self.assertTrue(json.loads(state.read_text())["kernel_retry"])
                search.search(directory, 1, None)
            saved = json.loads(state.read_text())
            self.assertEqual((saved["phase"], saved["index"], saved["wall_timeouts"]), (3, 2, 2))
            self.assertFalse((directory / "found.json").exists())

    @patch("search.may_be_candidate", return_value=True)
    def test_only_verifier_can_publish_and_recheck(self, _shape):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            search.write_json(directory / "cursor.json", search.snapshot(search.Cursor(phase=3, index=1)))
            with patch("search.verify", return_value="decoded test value") as check:
                search.search(directory, 1, None)
                found = json.loads((directory / "found.json").read_text())
                self.assertEqual((found["bits"], found["checker_fuel"]), ("", 1))
                search.search(directory, 1, None)
                self.assertEqual(check.call_count, 2)
            with patch("search.verify", return_value=None):
                with self.assertRaisesRegex(RuntimeError, "re-verification"):
                    search.search(directory, 1, None)

    def test_crashed_checker_is_an_infrastructure_failure(self):
        with patch("subprocess.run", return_value=subprocess.CompletedProcess([], -11)):
            with self.assertRaisesRegex(RuntimeError, "status -11"):
                search.verify("101", 3, None)
