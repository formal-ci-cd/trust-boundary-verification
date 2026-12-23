"""Store measured endpoint answers once, separated from the two input assumptions."""

import json
import sys
from pathlib import Path

from check260 import MODES, PIN, compare, design, encode, read, require, sha

P = Path(__file__).with_name("answers.jsonl")


def compact(rows):
    for k, r in sorted(rows.items()):
        yield [
            k,
            *[[r[m]["model"], r[m]["aggregate"], *r[m]["answers"]] for m in MODES],
        ]


def unpack(data):
    rows = {}
    for k, *observations in data:
        require(k not in rows, k)
        rows[k] = {}
        for tag, (model, aggregate, *answers) in zip(MODES, observations, strict=True):
            require(
                len(model) == 64
                and len(aggregate) == 13
                and set(aggregate) <= {"1", "0"},
                k,
            )
            rows[k][tag] = {"model": model, "aggregate": aggregate, "answers": answers}
    return rows


def main():
    ref = design()
    require(sha(encode(ref)) == PIN, "fixed inputs")
    if "--record" in sys.argv:
        blob = Path(sys.argv[1]).read_bytes()
        raw = read(blob)
        require(compare(raw, ref), "record")
        with P.open("x") as f:
            print(json.dumps({**raw["meta"], "pin": PIN, "raw": sha(blob)}), file=f)
            for line in compact(raw["rows"]):
                print(json.dumps(line, separators=(",", ":")), file=f)
    first, *data = P.read_bytes().splitlines()
    meta = read(first)
    rows = unpack(map(read, data))
    require(compare({"rows": rows, "pin": meta["pin"]}, ref), "recount")
    if len(sys.argv) > 1:
        other = read(Path(sys.argv[1]).read_bytes())
        require(
            compare(other, ref) and list(compact(rows)) == list(compact(other["rows"])),
            "repeat",
        )


if __name__ == "__main__":
    main()
