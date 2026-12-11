"""Compare the actual phase/index/fuel order with the independent Lean enumerator."""
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import search


class ReferenceSchedule(unittest.TestCase):
    def test_first_sixteen_phases(self):
        output = subprocess.check_output(
            ["lake", "env", "lean", "--run", "Schedule.lean", "16"],
            cwd=ROOT, text=True,
        )
        reference = [tuple(map(int, line.split())) for line in output.splitlines()]
        actual = [(j, i, search.fuel(j, i)) for j in range(16)
                  for i in range(search.phase_count(j))]
        self.assertEqual(actual, reference)
