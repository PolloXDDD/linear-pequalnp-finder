"""Compare the optimized finite explorer with the Lean semantics, including tape movement."""
import json
from pathlib import Path
import random
import subprocess
import unittest


BIN = Path(__file__).resolve().parents[3] / ".lake" / "build" / "bin"
NATIVE = BIN / "explore-cpp"
LEAN = BIN / "explore"


def run(exe, start, count):
    return json.loads(subprocess.check_output([exe, str(start), str(count)], cwd="/tmp"))


def unary(n):
    return [1] * n + [0]


def sequence(items, encode):
    return [bit for item in items for bit in [1, *encode(item)]] + [0]


def rank(horizon, word, extra, rules):
    def rule_bits(rule):
        source, target, reads, writes, moves = rule
        source_code = {2: 0, 0: 2}.get(source, source)
        return (unary(source_code) + unary(target) + sequence(reads, unary)
                + sequence(writes, unary) + sequence(moves, unary))

    bits = (unary(horizon) + sequence(word, lambda b: [b])
            + unary(extra) + sequence(rules, rule_bits))
    return (1 << len(bits)) - 1 + sum(b << i for i, b in enumerate(bits))


class NativeExploreTest(unittest.TestCase):
    def test_reference_ranges(self):
        rng = random.Random(19)
        # Includes phases with high valid-code density and shortlex boundaries.
        spans = [(0, 1 << 20), (266240, 4096), (536576, 4096),
                 (2**62 - 50, 100), (2**64 - 300, 299), (3, 0)]
        spans.extend((rng.getrandbits(k), 128) for k in range(17, 64, 3))
        for start, count in spans:
            with self.subTest(start=start, count=count):
                self.assertEqual(run(NATIVE, start, count), run(LEAN, start, count))

    def test_individual_traces(self):
        # Status and transition counts are independently asserted in addition to
        # the reference comparison. These cases all run through the C++ fast path.
        cases = [
            (3, [], 1, [(2, 2, [0, 0], [0, 0], [1, 3])], "running", 3),
            (2, [0, 1], 0, [(2, 3, [1], [2], [2]), (3, 1, [2], [0], [1])], "accepted", 2),
            (2, [], 0, [(2, 3, [0], [1], [0]), (3, 0, [1], [0], [0])], "rejected", 2),
            (2, [], 0, [(2, 1, [0], [], [1]), (2, 1, [0], [1], [0])], "stuck", 0),
            (0, [], 0, [], "running", 0),
        ]
        for horizon, word, extra, rules, outcome, steps in cases:
            i = rank(horizon, word, extra, rules)
            self.assertLess(i, 2**64 - 1)
            with self.subTest(ordinal=i):
                actual = run(NATIVE, i, 1)
                self.assertEqual(actual, run(LEAN, i, 1))
                self.assertEqual(actual["batch"][outcome], 1)
                self.assertEqual(actual["batch"]["transitions"], steps)

    def test_unbounded_lean_fallback(self):
        for start, count in [(2**64 - 1, 2), (10**100 + 123, 8), ("0009", "00000")]:
            with self.subTest(start=start, count=count):
                self.assertEqual(run(NATIVE, start, count), run(LEAN, start, count))

    def test_bad_arguments_match_lean(self):
        for args in [[], ["1"], ["0", "-1"], ["1z", "0"]]:
            def result(exe):
                p = subprocess.run([exe, *args], capture_output=True)
                return p.returncode, p.stdout, p.stderr
            with self.subTest(args=args):
                self.assertEqual(result(NATIVE), result(LEAN))


if __name__ == "__main__":
    unittest.main()
