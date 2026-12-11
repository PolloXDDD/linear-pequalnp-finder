"""Bindings for the optional C++ search accelerator. The persisted state is Python-owned."""

import ctypes
from pathlib import Path


LIBRARY = Path(__file__).resolve().parents[1] / ".lake/build/lib/liblevin.so"
UINT64_MAX = (1 << 64) - 1
UINT32_MAX = (1 << 32) - 1
MAX_SLICE = 1 << 20


class _SliceResult(ctypes.Structure):
    _fields_ = [
        ("pc", ctypes.c_uint32), ("spent", ctypes.c_uint32), ("produced", ctypes.c_uint32),
        ("offset", ctypes.c_int32), ("first_write", ctypes.c_int32), ("last_write", ctypes.c_int32),
    ]


class NativeRuntime:
    def __init__(self, path=LIBRARY):
        library = ctypes.CDLL(str(path))
        self._skip = library.skip_tickets
        self._skip.argtypes = [ctypes.c_uint64] * 3
        self._skip.restype = ctypes.c_uint64
        self._slice = library.bf_slice
        self._slice.argtypes = [
            ctypes.c_char_p, ctypes.POINTER(ctypes.c_uint32), ctypes.c_uint32,
            ctypes.c_uint32, ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint8),
            ctypes.POINTER(ctypes.c_char), ctypes.POINTER(_SliceResult),
        ]
        self._slice.restype = ctypes.c_int

    def skip(self, phase, index, limit):
        # Every larger ordinal remains available to the arbitrary-precision scheduler.
        if phase > UINT64_MAX or index > UINT64_MAX:
            return 0
        count = self._skip(phase, index, limit)
        if count > limit:
            raise RuntimeError("native scanner returned an invalid ticket count")
        return count

    def prepare(self, program, jumps):
        if len(program) > UINT32_MAX:
            return None
        return _Program(self._slice, program, jumps)


class _Program:
    def __init__(self, run_slice, program, jumps):
        self._slice = run_slice
        self._ops = program.encode("ascii")
        self._jumps = (ctypes.c_uint32 * len(program))()
        for start, end in jumps.items():
            self._jumps[start] = end

    def advance(self, vm, count):
        if not 0 < count <= MAX_SLICE:
            raise ValueError("native VM slice size is out of range")
        tape = (ctypes.c_uint8 * (2 * count + 1))()
        output = ctypes.create_string_buffer(count)
        origin = vm.pointer
        if len(vm.cells) < len(tape):
            for pos, value in vm.cells.items():
                offset = pos - origin
                if -count <= offset <= count:
                    tape[count + offset] = value
        else:
            for i in range(len(tape)):
                tape[i] = vm.cells.get(origin + i - count, 0)
        result = _SliceResult()
        ok = self._slice(self._ops, self._jumps, len(self._ops), vm.pc, count,
                         tape, output, ctypes.byref(result))
        if (ok != 1 or result.pc > len(self._ops) or result.spent > count
                or (result.pc < len(self._ops) and result.spent != count)
                or result.produced > result.spent or abs(result.offset) > result.spent
                or (result.first_write <= result.last_write and
                    (result.first_write < -result.spent or result.last_write > result.spent))):
            raise RuntimeError("native VM returned an incomplete or invalid slice")
        produced = output.raw[:result.produced]
        if produced.strip(b"01"):
            raise RuntimeError("native VM emitted a non-binary result")
        # The coordinate window is relative, even for an arbitrary-precision head.
        # Commit changes only after the complete native result passes validation.
        for offset in range(result.first_write, result.last_write + 1):
            pos = origin + offset
            value = tape[count + offset]
            if value:
                vm.cells[pos] = value
            else:
                vm.cells.pop(pos, None)
        vm.output.extend(produced.decode("ascii"))
        vm.pointer += result.offset
        vm.spent += result.spent
        vm.pc = result.pc
