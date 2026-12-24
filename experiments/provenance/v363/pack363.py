"""Extract just the two workflow files per pair. No verdict or case ID enters the pack."""

import json
import sys
from hashlib import sha256
from itertools import product
from pathlib import Path

PIN = "6835c97796263031300687a843f76b2a509a25ad2d554c6658115ecfe554f980"
HERE = Path(__file__).resolve().parent


def need(ok, where):
    if not ok:
        raise ValueError(where)


def encode(d):
    return (json.dumps(d, sort_keys=True, separators=(",", ":")) + "\n").encode()


def sha(b):
    return sha256(b).hexdigest()


def pairs():
    raw = (HERE / "inputs.json").read_bytes()
    need(sha(raw) == PIN, "inert panel")
    data = json.loads(raw)
    return product(data["senders"], data["readers"])


def pack(folder):
    source = folder.resolve()
    need(
        source.parent.parent.parent == HERE.parent / "v356"
        and source.name == "0"
        and source.parent.name == "inputs",
        "v356 only",
    )
    items = list(source.glob("*/.github/workflows"))
    fs = [
        (
            (p / "source.yml").read_bytes().decode(),
            (p / "reader.yml").read_bytes().decode(),
        )
        for p in items
    ]
    senders, readers = map(set, zip(*fs, strict=True))
    need(
        (len(senders), len(readers), len(fs)) == (16, 4, 64)
        and set(fs) == set(product(senders, readers)),
        "Cartesian product",
    )
    doc = encode(
        {
            n: sorted(items, key=lambda text: sha(text.encode()))
            for n, items in (("senders", senders), ("readers", readers))
        }
    )
    need(sha(doc) == PIN, "original YAML")
    return doc


if __name__ == "__main__":
    sys.stdout.buffer.write(pack(Path(sys.argv[1])))
