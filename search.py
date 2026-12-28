"""Resumable Levin search over programs producing SatSearch.Certificate bitstrings.

The tape machine below adapts Polylog's BrainfuckExecution (MIT, 2022):
https://github.com/polylog-cs/universal-search/blob/db3df1526133064c6ccbed1870e024d8f7c779c7/code/universal_search.py
The copyright and permission notice are in licenses/polylog-universal-search.txt.
"""

import argparse
from dataclasses import dataclass, field, fields
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from proofshape import may_be_candidate
from compact_tape import ByteTape, dump, read_cursor_record, restore_output


ROOT = Path(__file__).resolve().parent
CHECKER = ROOT / ".lake/build/bin/checkcert"
ALPHABET = "><+-.,[]"
VM_CHUNK = 4096
TICKET_CHUNK = 256
SCHEMA = 1

# The checksum-verified v1 cursor in levin-progress at cae124c. Decoding
# its 81,626,112-cell JSON tape into Python dicts can exhaust hosted runners.
LEGACY_LOOP_SIZE = 1_050_028_509
LEGACY_LOOP_SHA256 = "d96f3c398d21f6c7e9a85277027887ceaaf8039c523c27bbba3e878086f04d7a"
LEGACY_LOOP_PHASE = 80
LEGACY_LOOP_INDEX = 55_774_678


def code_length(index):
    """Length of the Elias gamma code of index+1."""
    return 2 * ((index + 1).bit_length() - 1) + 1


def phase_count(phase):
    return (1 << ((phase + 1) // 2)) - 1


def fuel(phase, index):
    return 1 << (phase - code_length(index))


def program_bits(index):
    """Shortlex: empty, 0, 1, 00, 01, ... . The gamma prefix is implicit."""
    return bin(index + 1)[3:]


def compile_generator(bits):
    if len(bits) % 3:
        return None
    program = "".join(ALPHABET[int(bits[i:i + 3], 2)] for i in range(0, len(bits), 3))
    stack = []
    jumps = {}
    for pc, cmd in enumerate(program):
        if cmd == "[":
            stack.append(pc)
        elif cmd == "]":
            if not stack:
                return None
            start = stack.pop()
            jumps[start] = pc
            jumps[pc] = start
    return None if stack else (program, jumps)


@dataclass
class Execution:
    pc: int = 0
    pointer: int = 0
    cells: ByteTape = field(default_factory=ByteTape)
    output: bytearray = field(default_factory=bytearray)
    spent: int = 0

    def __post_init__(self):
        self.cells = ByteTape.restore(self.cells)
        self.output = restore_output(self.output)

    @classmethod
    def restore(cls, saved):
        if saved is None:
            return cls()
        # The streaming reader already owns the tape; resume without a copy.
        return cls(**saved)

    def advance(self, program, jumps, count):
        for _ in range(count):
            if self.pc == len(program):
                return
            cmd = program[self.pc]
            value = self.cells.get(self.pointer, 0)
            if cmd == ">":
                self.pointer += 1
            elif cmd == "<":
                self.pointer -= 1
            elif cmd in "+-,":
                delta = 1 if cmd == "+" else -1
                value = 0 if cmd == "," else (value + delta) % 256
                if value:
                    self.cells[self.pointer] = value
                else:
                    self.cells.pop(self.pointer, None)
            elif cmd == ".":
                self.output.append(49 if value % 2 else 48)
            elif (cmd == "[" and value == 0) or (cmd == "]" and value != 0):
                self.pc = jumps[self.pc]
            self.pc += 1
            self.spent += 1


@dataclass
class Cursor:
    schema: int = SCHEMA
    phase: int = 1
    index: int = 0
    execution: dict | None = None
    kernel_retry: bool = False
    wall_timeouts: int = 0

    def advance(self, count=1):
        self.execution = None
        self.kernel_retry = False
        self.index += count
        if self.index == phase_count(self.phase):
            self.phase += 1
            self.index = 0


def snapshot(value):
    # Checkpoint serialization is synchronous and atomic; hold references to
    # the live tape and output rather than deep-copying large VM state.
    return {f.name: getattr(value, f.name) for f in fields(value)}


def read_cursor(path, native):
    if native is not None and path.stat().st_size == LEGACY_LOOP_SIZE:
        digest = hashlib.sha256()
        with path.open("rb") as file:
            for block in iter(lambda: file.read(1 << 20), b""):
                digest.update(block)
        if digest.hexdigest() == LEGACY_LOOP_SHA256:
            # The replacement starts on the same ticket, with its counters
            # intact. Drop only the VM tape, and only if the native probe
            # establishes that the ticket cannot emit a completed candidate.
            if native.skip(LEGACY_LOOP_PHASE, LEGACY_LOOP_INDEX, 1) != 1:
                raise RuntimeError("native probe did not recognize the saved nonhalting loop")
            return Cursor(phase=LEGACY_LOOP_PHASE, index=LEGACY_LOOP_INDEX, wall_timeouts=2)

    saved = read_cursor_record(path)
    if set(saved) != set(Cursor.__dataclass_fields__):
        raise ValueError("incomplete or unsupported cursor")
    return Cursor(**saved)


def write_json(path, obj):
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf8") as file:
        dump(obj, file)
        file.write("\n")
        file.flush()
        os.fsync(file.fileno())
    os.replace(tmp, path)


def verify(bits, budget, deadline):
    timeout = None if deadline is None else max(0, deadline - time.monotonic())
    result = subprocess.run(
        [CHECKER, str(budget)], input=bits + "\n", cwd=ROOT, text=True,
        stdout=subprocess.PIPE, timeout=timeout, check=False,
    )
    if result.returncode not in (0, 1, 2):
        raise RuntimeError(f"Lean checker failed with exit status {result.returncode}")
    return result.stdout if result.returncode == 0 else None


def generate(cursor, allowance, deadline, checkpoint, native=None):
    """Return (candidate or None, remaining verifier fuel, generation interrupted)."""
    payload = program_bits(cursor.index)
    if payload.startswith("0"):
        # A literal producer emits one bit per step.
        bits = payload[1:]
        return bits, allowance - len(bits), False
    if not payload:
        return None, 0, False
    compiled = compile_generator(payload[1:])
    if compiled is None:
        return None, 0, False
    program, jumps = compiled
    # A previous Python run may have stopped mid-loop on a generator that
    # has no output instruction. Its ticket cannot yield a certificate.
    if native is not None and "." not in program:
        return None, 0, False
    vm = Execution.restore(cursor.execution)
    compiled_vm = native.prepare(program, jumps) if native is not None else None
    while vm.pc < len(program) and vm.spent < allowance:
        count = min(VM_CHUNK, allowance - vm.spent)
        if compiled_vm is None:
            vm.advance(program, jumps, count)
        else:
            compiled_vm.advance(vm, count)
        if deadline is not None and time.monotonic() >= deadline:
            cursor.execution = snapshot(vm)
            return None, 0, True
        checkpoint(vm)
    if vm.pc < len(program):
        return None, 0, False
    # Retain finished generator state if an external timeout interrupts verification.
    if vm.output:
        cursor.execution = snapshot(vm)
    return vm.output.decode("ascii"), allowance - vm.spent, False


def search(directory, steps, seconds, native=None):
    state = directory / "cursor.json"
    witness = directory / "found.json"
    deadline = None if seconds is None else time.monotonic() + seconds
    if witness.exists():
        found = json.loads(witness.read_text())
        if verify(found["bits"], found["checker_fuel"], deadline) is None:
            raise RuntimeError("saved certificate failed re-verification")
        print(f"Lean verified the saved certificate in {witness}")
        return
    if state.exists():
        cursor = read_cursor(state, native)
    else:
        cursor = Cursor()
    if (cursor.schema != SCHEMA or cursor.phase < 1
            or not 0 <= cursor.index < phase_count(cursor.phase)):
        raise ValueError("unsupported or invalid cursor")
    last_save = time.monotonic()

    def checkpoint(vm=None):
        nonlocal last_save
        if time.monotonic() - last_save >= 5:
            if vm is not None:
                cursor.execution = snapshot(vm)
            write_json(state, snapshot(cursor))
            last_save = time.monotonic()

    completed = 0
    while steps is None or completed < steps:
        if deadline is not None and time.monotonic() >= deadline:
            break
        if native is not None and cursor.execution is None and not cursor.kernel_retry:
            limit = min(TICKET_CHUNK, phase_count(cursor.phase) - cursor.index)
            if steps is not None:
                limit = min(limit, steps - completed)
            skipped = native.skip(cursor.phase, cursor.index, limit)
            if skipped:
                cursor.advance(skipped)
                completed += skipped
                checkpoint()
                continue
        allocation = fuel(cursor.phase, cursor.index)
        bits, remaining, interrupted = generate(cursor, allocation, deadline, checkpoint, native)
        if interrupted:
            break
        if bits is not None and remaining > 0 and may_be_candidate(bits):
            # Even an infrastructure failure must leave this ticket replayable.
            write_json(state, snapshot(cursor))
            try:
                accepted = verify(bits, remaining, deadline)
            except subprocess.TimeoutExpired:
                cursor.wall_timeouts += 1
                if cursor.kernel_retry:
                    # This ticket already had a fresh batch. It recurs in every
                    # later phase. A slow proof cannot block all other candidates.
                    cursor.advance()
                else:
                    cursor.kernel_retry = True
                break
            if accepted is not None:
                write_json(witness, {"schema": SCHEMA, "phase": cursor.phase,
                                     "index": cursor.index, "checker_fuel": remaining,
                                     "bits": bits, "decoded": accepted})
                print(f"Lean verified a certificate in {witness}")
                return
        completed += 1
        cursor.advance()
        checkpoint()
    write_json(state, snapshot(cursor))
    print(f"Completed {completed} tickets. Next phase {cursor.phase}, index {cursor.index}. "
          f"External checker timeouts so far: {cursor.wall_timeouts}.")


def positive(text):
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--state-dir", required=True, type=Path)
    parser.add_argument("--steps", type=positive, help="maximum completed tickets in the batch")
    parser.add_argument("--seconds", type=positive, help="wall-clock batch limit")
    parser.add_argument("--native", action="store_true",
                        help="accelerate eligible tickets and VM steps with the built C++ library")
    args = parser.parse_args()
    native = None
    if args.native:
        from native.runtime import NativeRuntime
        try:
            native = NativeRuntime()
        except (OSError, AttributeError) as exc:
            parser.error(f"could not load the native search library: {exc}")
    if not CHECKER.is_file():
        parser.error("build the checker with lake build first")
    args.state_dir.mkdir(parents=True, exist_ok=True)
    # Lock the directory itself so no persistent lock file enters Git.
    fd = os.open(args.state_dir, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        search(args.state_dir, args.steps, args.seconds, native)
    finally:
        os.close(fd)


if __name__ == "__main__":
    if hasattr(sys, "set_int_max_str_digits"):
        sys.set_int_max_str_digits(0)
    main()
