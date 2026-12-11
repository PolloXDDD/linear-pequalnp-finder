"""Cheap necessary conditions for Checker.lean's data-only bit encoding."""

class _Invalid(Exception):
    pass


def may_be_candidate(bits: str) -> bool:
    """Reject incomplete syntax and unbound proof variables before starting Lean."""
    pos = 0

    def bit():
        nonlocal pos
        if pos >= len(bits) or bits[pos] not in "01":
            raise _Invalid
        pos += 1
        return bits[pos - 1] == "1"

    def unary():
        start = pos
        while bit():
            pass
        return pos - start - 1

    def number():
        value = 1
        for _ in range(unary()):
            value = 2 * value + bit()
        return value - 1

    def numbers():
        while bit():
            number()

    try:
        number()  # extra tapes
        while bit():  # one transition
            number()
            numbers()
            number()
            numbers()
            while bit():
                if bit():
                    bit()
        number()  # linear bound constant
        pending = [0]  # binder depths of expressions still to read
        while pending:
            depth = pending.pop()
            tag = unary()
            if tag == 0:
                if number() >= depth:
                    return False
            elif tag == 1:
                number()
                while bit():
                    unary()
            elif tag == 2:
                pending.extend((depth, depth))
            elif tag in (3, 4):
                pending.extend((depth + 1, depth))
            elif tag == 5:
                pending.extend((depth + 1, depth, depth))
            elif tag == 6:
                number()
            elif tag == 7:
                unary()
            elif tag == 8:
                number()
                number()
                pending.append(depth)
            else:
                return False
        return pos == len(bits)
    except _Invalid:
        return False
