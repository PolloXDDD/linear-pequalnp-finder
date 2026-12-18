// Fast paths for search.py. The instruction semantics adapt the Polylog
// BrainfuckExecution interpreter, MIT, copyright (c) 2022 polylog-cs.
// See licenses/polylog-universal-search.txt and the upstream revision in search.py.

#include "proofshape.hpp"

#include <algorithm>
#include <array>
#include <bit>
#include <cstdint>
#include <limits>
#include <numeric>
#include <string_view>

struct SliceResult {
    std::uint32_t pc;
    std::uint32_t spent;
    std::uint32_t produced;
    std::int32_t offset;
    std::int32_t first_write;
    std::int32_t last_write;
};

namespace {
constexpr unsigned probe_steps = 4096;
constexpr std::string_view alphabet = "><+-.,[]";
enum class Status { done, infinite, invalid };

// At a taken ']', the tested cell is nonzero. For a straight-line body
// only the writes at its final head position affect the next branch.
bool never_leaves_loop(const char* ops, unsigned open, unsigned close,
                       unsigned value, const SliceResult& state) {
    // [>[]+] and its left-moving/decrement variants.
    // After the taken branch, each iteration steps into a new blank cell,
    // skips the empty inner loop, and writes a nonzero byte there. The
    // write boundary moves with the head, so the outer branch stays taken.
    if (close - open == 5 && (ops[open + 1] == '>' || ops[open + 1] == '<') &&
        ops[open + 2] == '[' && ops[open + 3] == ']' &&
        (ops[open + 4] == '+' || ops[open + 4] == '-')) {
        return ops[open + 1] == '>' ? state.offset + 1 > state.last_write
                                    : state.offset - 1 < state.first_write;
    }
    int drift = 0;
    for (unsigned i = open + 1; i < close; ++i) {
        if (ops[i] == '[' || ops[i] == ']') return false;
        if (ops[i] == '>') ++drift;
        if (ops[i] == '<') --drift;
    }
    int position = 0;
    int delta = 0;
    for (unsigned i = open + 1; i < close; ++i) {
        if (ops[i] == '>') ++position;
        if (ops[i] == '<') --position;
        if (position != drift) continue;
        // A reset makes the branch value identical on every iteration.
        if (ops[i] == ',') return true;
        if (ops[i] == '+') ++delta;
        if (ops[i] == '-') --delta;
    }
    // The stationary loop visits value + n*delta modulo 256.
    if (drift == 0) return value % std::gcd(delta, 256) != 0;

    // The probe started on a blank tape. If the next test lies beyond
    // every write so far, the repeated body shifts the same boundary by
    // drift each time. Every future test starts from a fresh zero cell.
    const int next = state.offset + drift;
    const bool fresh = drift > 0 ? next > state.last_write : next < state.first_write;
    return fresh && delta % 256 != 0;
}

Status run_slice(const char* ops, const std::uint32_t* jumps, unsigned length,
                 unsigned pc, unsigned count, std::uint8_t* tape, char* output,
                 SliceResult& state, bool detect_infinite) noexcept {
    state = {pc, 0, 0, 0, 1, 0};
    auto* origin = tape + count;
    std::array<std::uint8_t, 2 * probe_steps + 1> saved_tape;
    unsigned saved_pc = 0;
    int saved_offset = 0;
    while (state.pc < length && state.spent < count) {
        // A deterministic generator can also cycle through nested loops.
        // Compare the full probe tape, never a hash. The output is write-only.
        if (detect_infinite && count <= probe_steps && state.spent >= 256) {
            if (std::has_single_bit(state.spent)) {
                saved_pc = state.pc;
                saved_offset = state.offset;
                std::copy_n(tape, 2 * count + 1, saved_tape.begin());
            } else if (saved_pc == state.pc && saved_offset == state.offset &&
                       std::equal(tape, tape + 2 * count + 1, saved_tape.begin())) {
                return Status::infinite;
            }
        }
        const auto cmd = ops[state.pc];
        auto& cell = origin[state.offset];
        switch (cmd) {
            case '>': ++state.offset; break;
            case '<': --state.offset; break;
            case '+':
            case '-':
            case ',':
                if (state.first_write > state.last_write) {
                    state.first_write = state.last_write = state.offset;
                } else {
                    state.first_write = std::min(state.first_write, state.offset);
                    state.last_write = std::max(state.last_write, state.offset);
                }
                if (cmd == ',') cell = 0;
                else if (cmd == '+') ++cell;
                else --cell;
                break;
            case '.':
                output[state.produced++] = (cell & 1) ? '1' : '0';
                break;
            case '[':
            case ']':
                if ((cmd == '[' && cell == 0) || (cmd == ']' && cell != 0)) {
                    const auto dest = jumps[state.pc];
                    if (dest >= length) return Status::invalid;
                    if (detect_infinite && cmd == ']' &&
                        never_leaves_loop(ops, dest, state.pc, cell, state)) {
                        return Status::infinite;
                    }
                    state.pc = dest;
                }
                break;
            default:
                return Status::invalid;
        }
        ++state.pc;
        ++state.spent;
    }
    return Status::done;
}

bool definitely_empty(std::uint64_t word, unsigned width, std::uint64_t allowance) {
    if (width == 0) return true;
    const auto bits = width - 1;  // low-order bits, excluding the producer tag
    if (((word >> bits) & 1) == 0) {
        if (bits >= allowance) return true;
        std::array<char, 64> literal;
        for (unsigned i = 0; i < bits; ++i)
            literal[i] = ((word >> (bits - i - 1)) & 1) ? '1' : '0';
        return !native_may_be_candidate({literal.data(), bits});
    }

    if (bits % 3 != 0) return true;
    const unsigned length = bits / 3;
    // A uint64_t ticket index carries at most 20 complete opcodes.
    std::array<char, 21> ops;
    std::array<std::uint32_t, 21> jumps{};
    std::array<unsigned, 21> stack;
    unsigned depth = 0;
    bool emits = false;
    for (unsigned i = 0; i < length; ++i) {
        const char cmd = alphabet[(word >> (bits - 3 * (i + 1))) & 7];
        ops[i] = cmd;
        if (cmd == '.') emits = true;
        if (cmd == '[') stack[depth++] = i;
        if (cmd == ']') {
            if (depth == 0) return true;
            const unsigned open = stack[--depth];
            jumps[open] = i;
            jumps[i] = open;
        }
    }
    if (depth != 0 || !emits) return true;

    const auto count = static_cast<unsigned>(std::min<std::uint64_t>(allowance, probe_steps));
    std::array<std::uint8_t, 2 * probe_steps + 1> tape;
    std::fill_n(tape.data(), 2 * count + 1, 0);
    std::array<char, probe_steps> output;
    SliceResult state;
    const auto status = run_slice(ops.data(), jumps.data(), length, 0, count,
                                  tape.data(), output.data(), state, true);
    if (status == Status::infinite) return true;
    if (status == Status::invalid) return false;
    if (state.spent >= allowance) return true;  // no verifier fuel left
    if (state.pc != length) return false;  // unfinished after the native probe
    return !native_may_be_candidate({output.data(), state.produced});
}
}  // namespace

// From a fresh ticket (no saved VM and no pending verifier retry), skip only
// the leading tickets known to yield no candidate for this phase. Pause on
// any viable or undecided ticket and before advancing into the next phase.
extern "C" std::uint64_t skip_tickets(std::uint64_t phase, std::uint64_t index,
                                      std::uint64_t limit) noexcept {
    std::uint64_t skipped = 0;
    const auto max = std::numeric_limits<std::uint64_t>::max();
    try {
        while (skipped < limit && index < max) {
            const auto word = index + 1;
            const unsigned width = std::bit_width(word) - 1;
            const unsigned code_length = 2 * width + 1;
            if (code_length > phase) break;
            const auto shift = phase - code_length;
            // The probe uses at most 4096 units. Saturation preserves all
            // comparisons here; the real verifier receives Python's exact fuel.
            const auto allowance = shift < 64 ? (std::uint64_t{1} << shift) : max;
            if (!definitely_empty(word, width, allowance)) break;
            ++index;
            ++skipped;
        }
    } catch (...) {
        // Leave the first uncertain ticket to the arbitrary-precision path.
    }
    return skipped;
}

// Execute at most count instructions against the caller's window, centered
// on the current head. Each instruction moves the head by at most one, so
// cells outside this window cannot be touched. Only the caller commits the
// resulting delta to its portable checkpoint.
extern "C" int bf_slice(const char* ops, const std::uint32_t* jumps,
                        std::uint32_t length, std::uint32_t pc, std::uint32_t count,
                        std::uint8_t* tape, char* output, SliceResult* result) noexcept {
    if (!ops || !jumps || !tape || !output || !result || pc > length || count > (1U << 20))
        return 0;
    return run_slice(ops, jumps, length, pc, count, tape, output, *result, false) == Status::done;
}
