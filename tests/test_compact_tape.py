import json
import random
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import compact_tape
import search


class CompactTapeTests(unittest.TestCase):
    def test_random_signed_tape_matches_dictionary(self):
        rng = random.Random(20261228)
        tape = compact_tape.ByteTape()
        reference = {}
        for _ in range(2000):
            base = rng.choice([0, -4096, 4096, 10**100, -10**100])
            pos = base + rng.randrange(-30, 30)
            value = rng.randrange(4)
            tape[pos] = value
            if value:
                reference[pos] = value
            else:
                reference.pop(pos, None)
            self.assertEqual(tape.get(pos, 0), reference.get(pos, 0))
        self.assertEqual(dict(tape), reference)
        self.assertEqual(len(tape), len(reference))
        for base in [-4098, -2, 4093, 10**100 - 3, -10**100 - 3]:
            values = bytearray(rng.randrange(4) for _ in range(20))
            tape.replace_window(base, values)
            for offset, value in enumerate(values):
                if value:
                    reference[base+offset] = value
                else:
                    reference.pop(base+offset, None)
            self.assertEqual(tape.window(base, len(values)), values)
            self.assertEqual(dict(tape), reference)

    def test_zero_page_released(self):
        tape = compact_tape.ByteTape()
        tape[-1] = 255
        tape.pop(-1)
        self.assertEqual(len(tape), 0)
        self.assertEqual(tape.pages, {})

    def test_legacy_streaming_and_compact_roundtrip(self):
        original = {"schema": 1, "phase": 80, "index": 55796182,
                    "execution": {"pc": 5, "pointer": -10**100,
                                  "cells": {"-4097": 255, "-1": 1,
                                            "0": 2, "4096": 3, str(10**100): 17},
                                  "output": ["1", "0", "1"], "spent": 987654},
                    "kernel_retry": False, "wall_timeouts": 2}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cursor.json"
            path.write_text(json.dumps(original))
            # Force tokens (including huge signed coordinates) across reads.
            with patch.object(compact_tape, "CHUNK", 128):
                cursor = search.read_cursor(path, None)
            self.assertEqual(dict(cursor.execution["cells"]),
                             {int(k): v for k, v in original["execution"]["cells"].items()})
            self.assertEqual(cursor.execution["output"], b"101")
            vm = search.Execution.restore(cursor.execution)
            self.assertIs(vm.cells, cursor.execution["cells"])
            self.assertIs(vm.output, cursor.execution["output"])
            self.assertIs(search.snapshot(vm)["cells"], vm.cells)
            search.write_json(path, search.snapshot(cursor))
            with patch.object(compact_tape, "CHUNK", 128):
                self.assertEqual(search.read_cursor(path, None), cursor)
            self.assertEqual(compact_tape.read_cursor_record(path, metadata_only=True),
                             {"phase": 80, "index": 55796182})

    def test_dense_tape_has_one_byte_per_cell_and_no_copy_on_save(self):
        tape = compact_tape.ByteTape()
        count = 1 << 20
        # Dense run occupies 256 pages instead of over a million dict entries.
        tape.replace_window(0, bytearray(b"\x01") * count)
        self.assertEqual(len(tape.pages) * compact_tape.PAGE_SIZE, count)
        cursor = search.Cursor(phase=80, index=55796182, execution={
            "pc": 5, "pointer": count, "cells": tape, "output": bytearray(b"1"), "spent": 123})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cursor.json"
            search.write_json(path, search.snapshot(cursor))
            self.assertLess(path.stat().st_size, 2 * count)
            restored = search.read_cursor(path, None)
            self.assertEqual(restored, cursor)

    def test_bad_legacy_tape_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "cursor.json"
            for tape in ['{"0":256}', '{"0":1,}', '{"x":1}']:
                p.write_text('{"execution":{"pc":0,"pointer":0,"cells":'+tape+
                             ',"output":[],"spent":0},"schema":1,"phase":1,"index":0,'
                             '"kernel_retry":false,"wall_timeouts":0}')
                with self.subTest(tape=tape), self.assertRaises(ValueError):
                    search.read_cursor(p,None)


if __name__ == "__main__":
    unittest.main()
