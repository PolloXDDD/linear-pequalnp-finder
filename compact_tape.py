"""Sparse, byte-packed VM tape and bounded-memory cursor serialization.

Old cursor JSON (one decimal key per nonzero cell) is read incrementally.
New cursors contain independently encoded pages; the search schedule and
VM state are unchanged. No copies of the complete tape are made on save.
"""
import base64
from collections.abc import MutableMapping
import json
import re

PAGE_SIZE = 4096
ENCODING = "byte-pages-v1"
CHUNK = 1 << 20


class ByteTape(MutableMapping):
    """Infinite signed-address byte tape; absent pages/cells are zero."""

    def __init__(self, cells=()):
        self.pages = {}
        self.counts = {}
        self.nonzero = 0
        if hasattr(cells, "items"):
            cells = cells.items()
        for pos, value in cells:
            self[pos] = value

    def __len__(self):
        return self.nonzero

    def __getitem__(self, pos):
        page, offset = divmod(pos, PAGE_SIZE)
        block = self.pages.get(page)
        if block is not None and block[offset]:
            return block[offset]
        raise KeyError(pos)

    def get(self, pos, default=None):
        page, offset = divmod(pos, PAGE_SIZE)
        block = self.pages.get(page)
        return (block[offset] or default) if block is not None else default

    def __setitem__(self, pos, value):
        if type(pos) is not int or type(value) is not int or not 0 <= value <= 255:
            raise ValueError("invalid tape cell")
        page, offset = divmod(pos, PAGE_SIZE)
        block = self.pages.get(page)
        if block is None:
            if not value:
                return
            block = self.pages[page] = bytearray(PAGE_SIZE)
            self.counts[page] = 0
        before = block[offset]
        block[offset] = value
        delta = int(bool(value)) - int(bool(before))
        self.nonzero += delta
        self.counts[page] += delta
        if not self.counts[page]:
            del self.pages[page], self.counts[page]

    def __delitem__(self, pos):
        if not self.get(pos, 0):
            raise KeyError(pos)
        self[pos] = 0

    def __iter__(self):
        for page, block in self.pages.items():
            for offset, value in enumerate(block):
                if value:
                    yield page * PAGE_SIZE + offset

    def __eq__(self, other):
        if isinstance(other, ByteTape):
            return self.pages == other.pages
        return super().__eq__(other)

    def window(self, start, length):
        result = bytearray(length)
        done = 0
        while done < length:
            page, offset = divmod(start + done, PAGE_SIZE)
            n = min(length - done, PAGE_SIZE - offset)
            block = self.pages.get(page)
            if block is not None:
                result[done:done+n] = block[offset:offset+n]
            done += n
        return result

    def replace_window(self, start, values):
        done = 0
        while done < len(values):
            page, offset = divmod(start + done, PAGE_SIZE)
            n = min(len(values) - done, PAGE_SIZE - offset)
            incoming = values[done:done+n]
            new_count = n - incoming.count(0)
            block = self.pages.get(page)
            if block is None:
                if not new_count:
                    done += n
                    continue
                block = self.pages[page] = bytearray(PAGE_SIZE)
                self.counts[page] = 0
            old_count = n - block[offset:offset+n].count(0)
            delta = new_count - old_count
            block[offset:offset+n] = incoming
            self.nonzero += delta
            self.counts[page] += delta
            if not self.counts[page]:
                del self.pages[page], self.counts[page]
            done += n

    def add_page(self, page, encoded):
        if page in self.pages:
            raise ValueError("duplicate tape page")
        data = base64.b64decode(encoded, validate=True)
        if len(data) != PAGE_SIZE:
            raise ValueError("incorrect tape page size")
        nonzero = PAGE_SIZE - data.count(0)
        if not nonzero:
            raise ValueError("noncanonical empty tape page")
        self.pages[page] = bytearray(data)
        self.counts[page] = nonzero
        self.nonzero += nonzero

    @classmethod
    def restore(cls, value):
        if isinstance(value, cls):
            return value
        if isinstance(value, dict) and value.get("encoding") == ENCODING:
            if value.get("page_size") != PAGE_SIZE or set(value) != {"encoding", "page_size", "pages"}:
                raise ValueError("unsupported compact tape")
            tape = cls()
            for page, data in value["pages"].items():
                tape.add_page(int(page), data)
            return tape
        return cls((int(pos), v) for pos, v in value.items())


def restore_output(value):
    if isinstance(value, bytearray):
        return value
    result = bytearray()
    if isinstance(value, dict) and value.get("encoding") == "ascii-bits-v1":
        if set(value) != {"encoding", "chunks"}:
            raise ValueError("unsupported output")
        value = value["chunks"]
    for chunk in value:
        if not isinstance(chunk, str) or set(chunk) - {"0", "1"}:
            raise ValueError("invalid VM output")
        result.extend(chunk.encode("ascii"))
    return result


def dump(value, file):
    """Write directly to an open text file; hold at most one encoded page."""
    if isinstance(value, ByteTape):
        file.write('{"encoding":"byte-pages-v1","page_size":4096,"pages":{')
        for i, page in enumerate(sorted(value.pages)):
            if i:
                file.write(",")
            file.write(json.dumps(str(page)) + ':"')
            file.write(base64.b64encode(value.pages[page]).decode("ascii"))
            file.write('"')
        file.write("}}")
    elif isinstance(value, bytearray):
        file.write('{"encoding":"ascii-bits-v1","chunks":[')
        for start in range(0, len(value), CHUNK):
            if start:
                file.write(",")
            file.write(json.dumps(value[start:start+CHUNK].decode("ascii")))
        file.write("]}")
    elif isinstance(value, dict):
        file.write("{")
        for i, (key, item) in enumerate(value.items()):
            if i:
                file.write(",")
            file.write(json.dumps(str(key)) + ":")
            dump(item, file)
        file.write("}")
    else:
        json.dump(value, file, separators=(",", ":"))


class Reader:
    """Incremental reader for generated cursor JSON, never reading the whole tape."""
    pair = re.compile(r'\s*"(-?(?:0|[1-9][0-9]*))"\s*:\s*(0|[1-9][0-9]*)\s*([,}])')
    decoder = json.JSONDecoder()

    def __init__(self, file):
        self.file = file
        self.buf = ""
        self.pos = 0
        self.eof = False

    def fill(self):
        self.buf = self.buf[self.pos:]
        self.pos = 0
        chunk = self.file.read(CHUNK)
        self.buf += chunk
        self.eof = not chunk

    def whitespace(self):
        while True:
            while self.pos < len(self.buf) and self.buf[self.pos] in " \t\r\n":
                self.pos += 1
            if self.pos < len(self.buf) or self.eof:
                return
            self.fill()

    def peek(self):
        self.whitespace()
        return self.buf[self.pos:self.pos+1]

    def take(self, token):
        if self.peek() != token:
            raise ValueError(f"invalid cursor JSON: expected {token!r}")
        self.pos += 1

    def scalar(self):
        self.whitespace()
        while True:
            try:
                value, end = self.decoder.raw_decode(self.buf, self.pos)
            except json.JSONDecodeError:
                if self.eof:
                    raise ValueError("invalid cursor JSON") from None
            else:
                if end < len(self.buf) or self.eof:
                    self.pos = end
                    return value
            self.fill()

    def keys(self):
        self.take("{")
        if self.peek() == "}":
            self.take("}")
            return
        while True:
            key = self.scalar()
            if not isinstance(key, str):
                raise ValueError("invalid object key")
            self.take(":")
            yield key
            token = self.peek()
            if token == "}":
                self.take("}")
                return
            self.take(",")

    def array(self):
        self.take("[")
        if self.peek() == "]":
            self.take("]")
            return
        while True:
            yield self.scalar()
            if self.peek() == "]":
                self.take("]")
                return
            self.take(",")

    def cells(self):
        # All existing v1 cursors use a decimal-string keyed sparse object.
        self.take("{")
        if self.peek() == "}":
            self.take("}")
            return ByteTape()
        # Detect the compact marker without consuming a huge object.
        while len(self.buf) - self.pos < 64 and not self.eof:
            self.fill()
        if self.buf[self.pos:self.pos+10] == '"encoding"':
            if self.scalar() != "encoding":
                raise ValueError("invalid compact tape")
            self.take(":")
            if self.scalar() != ENCODING:
                raise ValueError("unknown tape encoding")
            self.take(",")
            if self.scalar() != "page_size":
                raise ValueError("missing page size")
            self.take(":")
            if self.scalar() != PAGE_SIZE:
                raise ValueError("incorrect page size")
            self.take(",")
            if self.scalar() != "pages":
                raise ValueError("missing tape pages")
            self.take(":")
            tape = ByteTape()
            for page in self.keys():
                tape.add_page(int(page), self.scalar())
            self.take("}")
            return tape
        tape = ByteTape()
        while True:
            # Fast path for the old format: match one entry at a time, including
            # its delimiter (so a token split across a read is never truncated).
            if len(self.buf) - self.pos < 128 and not self.eof:
                self.fill()
            match = self.pair.match(self.buf, self.pos)
            if match is None:
                # An arbitrary precision position may span a read boundary.
                if not self.eof:
                    self.fill()
                    match = self.pair.match(self.buf, self.pos)
                if match is None:
                    raise ValueError("invalid legacy tape entry")
            tape[int(match[1])] = int(match[2])
            self.pos = match.end()
            if match[3] == "}":
                return tape

    def output(self):
        result = bytearray()
        if self.peek() == "[":
            for bit in self.array():
                if bit not in ("0", "1"):
                    raise ValueError("invalid legacy output bit")
                result.extend(bit.encode("ascii"))
            return result
        self.take("{")
        if self.scalar() != "encoding":
            raise ValueError("missing output encoding")
        self.take(":")
        if self.scalar() != "ascii-bits-v1":
            raise ValueError("unknown output encoding")
        self.take(",")
        if self.scalar() != "chunks":
            raise ValueError("missing output chunks")
        self.take(":")
        for chunk in self.array():
            if not isinstance(chunk, str) or set(chunk) - {"0", "1"}:
                raise ValueError("invalid output bits")
            result.extend(chunk.encode("ascii"))
        self.take("}")
        return result

    def execution(self):
        if self.peek() == "n":
            result = self.scalar()
            if result is not None:
                raise ValueError("invalid execution")
            return None
        data = {}
        for key in self.keys():
            if key == "cells":
                data[key] = self.cells()
            elif key == "output":
                data[key] = self.output()
            else:
                data[key] = self.scalar()
        if set(data) != {"pc", "pointer", "cells", "output", "spent"}:
            raise ValueError("invalid execution fields")
        return data


def read_cursor_record(path, metadata_only=False):
    with path.open(encoding="utf-8") as file:
        reader = Reader(file)
        data = {}
        for key in reader.keys():
            if key == "execution":
                data[key] = reader.execution()
            else:
                data[key] = reader.scalar()
            if metadata_only and "phase" in data and "index" in data:
                # Both formats produced by the writer place these fields
                # before the potentially huge execution payload.
                return {"phase": data["phase"], "index": data["index"]}
        if reader.peek():
            raise ValueError("trailing cursor JSON")
        return data
