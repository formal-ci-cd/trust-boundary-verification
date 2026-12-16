"""After the pilot: look for dissimilar source flags or rights, and accidental equality."""

import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from study import PIN, check, read, sha, solve


def one(folder, key, source):
    d = folder / key
    rec = read(source / key / "result.json")
    original = source / key / "test.smv"
    check(sha(original) == rec["model"], "model")
    d.mkdir()
    # Remove no equations. Insert only 4 definitions into main.
    text = original.read_text()
    pos = text.index("MODULE left(")
    expectations = {
        "lineage_split": "test_complete & (a.pair_linked xor b.pair_linked)",
        "rights_split": "test_complete & (a.pair_right xor b.pair_right)",
        "lineage_bypass": "test_changed & !test_linked",
        "unused": "test_linked & test_same",
    }
    more = "".join(f"  test_{k} := {v};\n" for k, v in expectations.items())
    dst = d / "test.smv"
    dst.write_text(text[:pos] + more + text[pos:])
    r = solve(d, "bdd", list(expectations))
    r.update(key=key, original=sha(original), model=sha(dst))
    return r


def main(path, out, design):
    check(sha(design) == PIN, "expected input")
    keys = sorted(read(design))
    out.mkdir()
    with ThreadPoolExecutor(3) as pool, (out / "reports.jsonl").open("x") as f:
        for row in pool.map(lambda k: one(out, k, path), keys):
            print(json.dumps(row), file=f, flush=True)
    print(
        Counter(
            k
            for l in (out / "reports.jsonl").read_text().splitlines()
            for k, v in json.loads(l).get("answers", {"unknown": True}).items()
            if v
        )
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
