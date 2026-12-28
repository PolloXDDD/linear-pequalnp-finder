"""Run the optimized scheduler and VM against the Python reference."""

import hashlib
import json
from pathlib import Path
import random
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import search
from native.runtime import NativeRuntime


def generator(commands):
    return "1" + "".join(f"{search.ALPHABET.index(cmd):03b}" for cmd in commands)


def index(bits):
    return int("1" + bits, 2) - 1


def candidate(symbols=("0", "100", "101"), constant="100"):
    # State 2 reads each initial symbol. A mock checker observes the proof
    # reference without claiming a SAT discovery.
    rules = "".join("1" + "101" + "1" + sym + "0" + "0" + "100" + "100"
                    for sym in symbols)
    return "0" + rules + "0" + constant + "1000"


class NativeSearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.native = NativeRuntime()

    def test_resumed_slices_match_python_on_both_sides_of_the_tape(self):
        rng = random.Random(4101)
        programs = ["", "-", "[.].", "<+++[>++<-]>.,.", "+[.+.+]", ">>[-<<+>>]<<+."]
        programs += ["".join(rng.choice("><+-.,") for _ in range(80)) for _ in range(15)]
        for program in programs:
            ops, jumps = search.compile_generator(generator(program)[1:])
            compiled = self.native.prepare(ops, jumps)
            start = 10**100 * rng.choice([-1, 1])
            initial = search.Execution(pointer=start, cells={start - 3: 255, start + 2: 50})
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "vm.json"
                search.write_json(path, search.snapshot(initial))
                saved = json.loads(path.read_text())
            reference = search.Execution.restore(saved)
            native = search.Execution.restore(saved)
            with self.subTest(program=program, start=start):
                for i in range(12):
                    count = [1, 7, 8, 113][i % 4]
                    reference.advance(ops, jumps, count)
                    compiled.advance(native, count)
                    self.assertEqual(native, reference)

    def test_mid_vm_checkpoint_matches_reference(self):
        ordinal = index(generator("<+++[>+.<-]>."))
        cursors = [search.Cursor(index=ordinal), search.Cursor(index=ordinal)]
        with patch.object(search, "VM_CHUNK", 4):
            for _ in range(5):
                results = [search.generate(cursor, 100, 0, lambda _: None, runtime)
                           for cursor, runtime in zip(cursors, [None, self.native])]
                self.assertEqual(results[0], results[1])
                self.assertTrue(results[0][2])
                with tempfile.TemporaryDirectory() as tmp:
                    paths = [Path(tmp) / f"{i}.json" for i in range(2)]
                    for path, cursor in zip(paths, cursors):
                        search.write_json(path, search.snapshot(cursor))
                    self.assertEqual(paths[0].read_bytes(), paths[1].read_bytes())
                    cursors = [search.read_cursor(path, None) for path in paths]
            self.assertEqual(search.generate(cursors[0], 100, None, lambda _: None),
                             search.generate(cursors[1], 100, None, lambda _: None, self.native))

    def _batch(self, path, phase, start, batches, runtime):
        state = path / "cursor.json"
        search.write_json(state, search.snapshot(search.Cursor(phase=phase, index=start)))
        calls = []

        def reject(bits, remaining, deadline):
            calls.append((bits, remaining))
            return None

        with patch("search.verify", side_effect=reject):
            for steps in batches:
                search.search(path, steps, None, runtime)
        self.assertFalse((path / "found.json").exists())
        return json.loads(state.read_text()), calls

    def test_scheduler_matches_reference_across_saves_phase_changes_and_candidates(self):
        target = index("0" + candidate())
        for phase, start, batches in [(20, 1017, [5, 31, 125]),
                                      (128, target - 3, [3, 1, 60]),
                                      (140, 2**68 + 123, [3, 8])]:
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
                ref = self._batch(Path(a), phase, start, [sum(batches)], None)
                opt = self._batch(Path(b), phase, start, batches, self.native)
                self.assertEqual(ref, opt)
                if phase == 128:
                    self.assertIn(candidate(), [bits for bits, _ in opt[1]])

    def test_missing_initial_symbols_and_zero_constant_cannot_certify(self):
        impossible = [candidate(constant="0"), candidate(symbols=()),
                      candidate(symbols=("0", "100", "100"))]
        for bits in impossible:
            self.assertTrue(search.may_be_candidate(bits))
            self.assertEqual(self.native.skip(128, index("0" + bits), 1), 1)
        self.assertEqual(self.native.skip(128, index("0" + candidate()), 1), 0)

    def test_native_scan_is_bounded_and_cannot_publish(self):
        phase = 128
        target = index("0" + candidate())
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            state = path / "cursor.json"
            search.write_json(state, search.snapshot(search.Cursor(phase=phase, index=target - 5)))
            with patch("search.verify", side_effect=subprocess.TimeoutExpired("checkcert", 1)) as verify:
                search.search(path, 6, None, self.native)
            verify.assert_called_once()
            saved = json.loads(state.read_text())
            self.assertEqual((saved["phase"], saved["index"], saved["kernel_retry"]), (phase, target, True))
            self.assertFalse((path / "found.json").exists())
            with patch("search.verify", return_value=None):
                search.search(path, 1, None, self.native)
            self.assertEqual(json.loads(state.read_text())["index"], target + 1)

    def test_unbounded_output_loops_and_unknown_termination(self):
        # The first two walk along a fresh tape, the third resets its test
        # cell, the fourth tests an odd byte, and the last has a nested cycle.
        for program in ("+[>+.]", "-[<-.]", "+[,+.]", "+[.++]", "+[.[-]+]"):
            with self.subTest(program=program):
                self.assertEqual(self.native.skip(120, index(generator(program)), 1), 1)
        # A nested loop needs more than 4096 steps but eventually halts.
        # The scanner must return it to the resumable interpreter.
        slow = index(generator("-[>-[.-]<-]"))
        self.assertEqual(self.native.skip(120, slow, 1), 0)

    def test_traveling_nested_loop_is_proven_nonhalting(self):
        self.assertEqual(index(generator("+.[>[]+]")), search.LEGACY_LOOP_INDEX)
        for program in ("+.[>[]+]", "-.[<[]-]"):
            with self.subTest(program=program):
                self.assertEqual(self.native.skip(80, index(generator(program)), 1), 1)

    def test_matching_legacy_checkpoint_resumes_without_loading_the_tape(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            state = path / "cursor.json"
            old = b"synthetic fixture representing the historical large checkpoint"
            state.write_bytes(old)
            with patch.object(search, "LEGACY_LOOP_SIZE", len(old)), patch.object(
                    search, "LEGACY_LOOP_SHA256", hashlib.sha256(old).hexdigest()):
                with patch.object(self.native, "skip", return_value=0):
                    with self.assertRaisesRegex(RuntimeError, "did not recognize"):
                        search.search(path, 1, None, self.native)
                self.assertEqual(state.read_bytes(), old)
                with patch("search.verify") as verify:
                    search.search(path, 1, None, self.native)
                    verify.assert_not_called()
            saved = json.loads(state.read_text())
            self.assertEqual(saved, search.snapshot(search.Cursor(
                phase=80, index=search.LEGACY_LOOP_INDEX + 1, wall_timeouts=2)))

    def test_same_size_other_checkpoint_is_not_migrated(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "cursor.json"
            cursor = search.Cursor(phase=80, index=100)
            search.write_json(state, search.snapshot(cursor))
            with patch.object(search, "LEGACY_LOOP_SIZE", state.stat().st_size):
                self.assertEqual(search.read_cursor(state, self.native), cursor)

    def test_native_failure_preserves_durable_cursor(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            state = path / "cursor.json"
            search.write_json(state, search.snapshot(search.Cursor(phase=10, index=6)))
            before = state.read_bytes()
            with patch.object(self.native, "_skip", return_value=1000):
                with self.assertRaisesRegex(RuntimeError, "invalid ticket count"):
                    search.search(path, 5, None, self.native)
            self.assertEqual(state.read_bytes(), before)
            self.assertFalse((path / "found.json").exists())

    def test_resume_saved_python_loop_with_no_output(self):
        # An actual pre-upgrade cursor from phase 53 was in this loop.
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            vm = search.Execution(pc=2, cells={0: 1}, spent=605798400)
            ticket = index(generator("+[]"))
            cursor = search.Cursor(phase=53, index=ticket, execution=search.snapshot(vm))
            search.write_json(path / "cursor.json", search.snapshot(cursor))
            with patch.object(self.native, "prepare", side_effect=AssertionError):
                search.search(path, 1, None, self.native)
            saved = json.loads((path / "cursor.json").read_text())
            self.assertEqual(saved["index"], ticket + 1)
            self.assertIsNone(saved["execution"])


if __name__ == "__main__":
    unittest.main()
