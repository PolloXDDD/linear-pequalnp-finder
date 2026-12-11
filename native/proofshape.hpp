#pragma once

#include <cstddef>
#include <limits>
#include <string_view>
#include <vector>

namespace proofshape_detail {

class Reader {
    std::string_view bits_;
    std::size_t pos_ = 0;
    bool valid_ = true;

public:
    explicit Reader(std::string_view bits) : bits_(bits) {}

    bool valid() const { return valid_; }
    bool finished() const { return valid_ && pos_ == bits_.size(); }

    bool bit() {
        if (pos_ < bits_.size()) {
            const char c = bits_[pos_++];
            if (c == '1') return true;
            if (c == '0') return false;
        }
        valid_ = false;
        return false;
    }

    std::size_t unary() {
        std::size_t count = 0;
        while (bit()) ++count;
        return count;
    }

    // Large identifiers exceed every binder depth and initial symbol.
    // Consume all their bits but saturate the value.
    std::size_t number() {
        const std::size_t width = unary();
        if (width > bits_.size() - pos_) {
            valid_ = false;
            return 0;
        }
        if (width >= std::numeric_limits<std::size_t>::digits) {
            for (std::size_t i = 0; i < width; ++i) bit();
            return std::numeric_limits<std::size_t>::max();
        }
        std::size_t value = 1;
        for (std::size_t i = 0; i < width; ++i) value = 2 * value + bit();
        return value - 1;
    }

    void numbers() {
        while (bit()) number();
    }
};

} // namespace proofshape_detail

// In addition to the syntax from proofshape.py, check two necessary conditions
// proved in Initial.lean. The machine must take a step on [], [0], and [1].
// Only the Lean checker can certify a candidate.
inline bool native_may_be_candidate(std::string_view bits) {
    proofshape_detail::Reader r(bits);
    r.number(); // extra tapes
    unsigned initial_symbols = 0;
    while (r.bit()) {
        const auto source = r.number();
        if (r.bit()) {
            const auto symbol = r.number();
            if (source == 2 && symbol < 3) initial_symbols |= 1U << symbol;
            r.numbers(); // remaining heads
        }
        r.number();  // destination
        r.numbers(); // writes
        while (r.bit()) {
            if (r.bit()) r.bit(); // left, stay, or right
        }
    }
    const auto constant = r.number();
    if (!r.valid() || constant == 0 || initial_symbols != 0b111) return false;

    // Subterms are read in preorder. Each pending entry is the binder depth
    // for a later subterm; depth always fits since each binder consumes bits.
    std::vector<std::size_t> pending;
    std::size_t depth = 0;
    for (;;) {
        switch (r.unary()) {
        case 0: // bound variable
            if (r.number() >= depth) return false;
            break;
        case 1: // constant and its universe levels
            r.number();
            while (r.bit()) r.unary();
            break;
        case 2: // application: function, argument
            pending.push_back(depth);
            continue;
        case 3: // lambda: domain, body
        case 4: // forall: domain, body
            pending.push_back(depth + 1);
            continue;
        case 5: // let: type, value, body
            pending.push_back(depth + 1);
            pending.push_back(depth);
            continue;
        case 6: // natural literal
            r.number();
            break;
        case 7: // sort
            r.unary();
            break;
        case 8: // projection: two indices, then an expression at this depth
            r.number();
            r.number();
            if (!r.valid()) return false;
            continue;
        default:
            return false;
        }
        if (!r.valid()) return false;
        if (pending.empty()) return r.finished();
        depth = pending.back();
        pending.pop_back();
    }
}
