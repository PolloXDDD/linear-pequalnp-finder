// Fast path for the finite experiments in Explorer.lean. The top set bit in
// ordinal + 1 is the end marker; all lower bits are consumed least significant first.
#include <algorithm>
#include <bit>
#include <charconv>
#include <cstdint>
#include <cstdio>
#include <filesystem>
#include <iostream>
#include <limits>
#include <string_view>
#include <vector>
#include <unistd.h>

using Ordinal = std::uint64_t;

struct Reader {
    Ordinal bits;

    unsigned bit() {
        const unsigned b = bits & 1;
        bits >>= 1;
        return b;
    }

    unsigned unary() {
        const auto n = std::countr_one(bits);
        // Consuming the end marker (including a run of 64 ones) leaves zero.
        bits = n >= 63 ? 0 : bits >> (n + 1);
        return n;
    }

    void skip_numbers() {
        while (bit()) unary();
    }
};

struct Totals {
    Ordinal experiments = 0, transitions = 0;
    Ordinal accepted = 0, rejected = 0, stuck = 0, running = 0;
    unsigned last_state = 0;

    void print(Ordinal start, Ordinal end) const {
        std::cout << "{\"start\":\"" << start << "\",\"next\":\"" << end
                  << "\",\"batch\":{\"transitions\":" << transitions
                  << ",\"stuck\":" << stuck << ",\"running\":" << running
                  << ",\"rejected\":" << rejected << ",\"lastState\":";
        if (experiments) std::cout << last_state;
        else std::cout << "null";
        std::cout << ",\"experiments\":" << experiments << ",\"accepted\":" << accepted << "}}\n";
    }
};

struct Tape {
    std::vector<unsigned> left, right;
    unsigned head = 0;

    void write_move(unsigned symbol, unsigned move) {
        head = symbol;
        if (!move) return;
        // In each stack the closest cell is at the back.
        auto& ahead = move == 1 ? left : right;
        auto& behind = move == 1 ? right : left;
        behind.push_back(symbol);
        if (ahead.empty()) head = 0;
        else {
            head = ahead.back();
            ahead.pop_back();
        }
    }
};

struct Rule {
    unsigned source, next;
    std::vector<unsigned> read, write, move;
};

std::vector<unsigned> numbers(Reader& r) {
    std::vector<unsigned> xs;
    while (r.bit()) xs.push_back(r.unary());
    return xs;
}

// A missing rule, or the first matching rule with invalid write/move lengths,
// is stuck. Every read tests the tape heads from before the transition.
void simulate(Reader word, Reader table, unsigned extra_tapes, unsigned horizon, Totals& totals) {
    std::vector<Tape> tapes(extra_tapes + 1);
    if (word.bit()) {
        tapes[0].head = word.bit() + 1;
        auto& right = tapes[0].right;
        while (word.bit()) right.push_back(word.bit() + 1);
        std::reverse(right.begin(), right.end());
    }
    std::vector<Rule> rules;
    while (table.bit()) {
        const auto code = table.unary();
        const auto source = code == 0 ? 2 : code == 2 ? 0 : code;
        rules.push_back({source, table.unary(), numbers(table), numbers(table), numbers(table)});
    }
    for (unsigned t = 0; t < horizon; ++t) {
        const Rule* match = nullptr;
        for (const auto& rule : rules) {
            if (rule.source != totals.last_state || rule.read.size() != tapes.size()) continue;
            bool equal = true;
            for (std::size_t i = 0; i < tapes.size(); ++i) {
                if (tapes[i].head != rule.read[i]) { equal = false; break; }
            }
            if (equal) { match = &rule; break; }
        }
        if (!match || match->write.size() != tapes.size() || match->move.size() != tapes.size()) {
            ++totals.stuck;
            return;
        }
        for (std::size_t i = 0; i < tapes.size(); ++i) {
            tapes[i].write_move(match->write[i], match->move[i]);
        }
        ++totals.transitions;
        totals.last_state = match->next;
        if (match->next == 0) { ++totals.rejected; return; }
        if (match->next == 1) { ++totals.accepted; return; }
    }
    ++totals.running;
}

void visit(Ordinal ordinal, Totals& totals) {
    Reader r{ordinal + 1};
    const auto horizon = r.unary();
    const Reader word = r;
    while (r.bit()) r.bit();
    const auto extra_tapes = r.unary();
    const Reader table = r;
    while (r.bit()) {
        r.unary();  // source
        r.unary();  // next
        r.skip_numbers();  // read
        r.skip_numbers();  // write
        r.skip_numbers();  // move
    }
    if (r.bits != 1) return;  // truncated description or unused suffix
    ++totals.experiments;
    totals.last_state = 2;
    if (!horizon) ++totals.running;
    else if (!(table.bits & 1)) ++totals.stuck;
    else simulate(word, table, extra_tapes, horizon, totals);
}

bool decimal(std::string_view s, Ordinal& n) {
    const auto end = s.data() + s.size();
    const auto [p, ec] = std::from_chars(s.data(), end, n);
    return ec == std::errc{} && p == end;
}

int main(int argc, char** argv) {
    Ordinal start, count;
    const auto max = std::numeric_limits<Ordinal>::max();
    if (argc != 3 || !decimal(argv[1], start) || !decimal(argv[2], count) ||
        count > max - start || count > max / 64) {
        // Preserve Lean Nat and its CLI syntax outside the native arithmetic range.
        // Resolve relative to the binary, even if the caller changes working directory.
        const auto lean = std::filesystem::read_symlink("/proc/self/exe").parent_path() / "explore";
        execv(lean.c_str(), argv);
        std::perror("execv explore");
        return 1;
    }
    const auto end = start + count;
    Totals totals;
    for (auto i = start; i < end; ++i) visit(i, totals);
    totals.print(start, end);
}
