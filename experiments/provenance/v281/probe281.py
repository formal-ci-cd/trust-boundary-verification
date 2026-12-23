"""Rerun the selected generation's 14 BDD questions and verify prior answers."""

import resource
import sys
from itertools import product
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v273"))
from serial273 import PIN, design, dump, frozen, read, require, sha, trial


def main(d, b, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    if not audit:
        d.mkdir()
    ref = design()
    require(sha(frozen(ref)) == PIN, "inputs")
    prior = [
        read(line)
        for line in (V / "v273" / "answers.jsonl").read_bytes().splitlines()[1:]
    ]
    rows = {}
    for first, last, write in product("RA", "KR", "01"):
        key = first + "A" + last + "-failure-" + write
        r = trial(d, b, key, ref[key], 2, audit)
        [bits] = [x[4] for x in prior if x[0] == key]
        require(
            r.get("observed")
            == bits
            == "".join(str(int(bit)) for bit in ref[key]["expected"][2]),
            key,
        )
        rows[key] = r
    if not audit:
        dump(d / "bdd.json", rows)
    require(read((d / "bdd.json").read_bytes()) == rows, "BDD")
    print(len(rows) * 14, "BDD")


if __name__ == "__main__":
    main(
        Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), "--audit" in sys.argv
    )
