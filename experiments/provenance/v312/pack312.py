"""Reduce the checked run to answer vectors; count existential and universal claims separately."""

import json
import sys
from collections import Counter
from pathlib import Path

from check312 import KEYS, LOCK, panel, read, require, score, sha

P = Path(__file__).resolve().parent


def compress(path):
    raw = path.read_bytes()
    data = read(raw)
    rows = [[k, v] for k, v, *_ in data["rows"]]
    stats = score(rows, panel(False))
    require(
        data["pin"] == LOCK
        and stats == data["summary"]
        and not stats["wrong"]
        and not stats["unknown"],
        "source",
    )
    return (
        json.dumps(
            {"pin": LOCK, "tools": data["tools"], "source": sha(raw), "summary": stats},
            sort_keys=True,
        )
        + "\n"
        + "".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rows)
    ).encode()


def classes(values):
    c = Counter()
    for v in values:
        b = {k: x == "1" for k, x in zip(KEYS, v[: len(KEYS)], strict=True)}
        c["all"] += 1
        if not b[""]:
            c["unreachable"] += 1
            require("1" not in v[: len(KEYS)], "vacuity")
            continue
        c["reached"] += 1
        require(b["_branch"] == b["_entry_branch"], "branch monotonicity")
        for s in ("yes", "no"):
            c["some_" + s] += b["_only_" + s]
            c["entry_" + s] += b["_entry_only_" + s]
            c["all_" + s] += not (b["_no" if s == "yes" else "_yes"] or b["_stuck"])
            c["later_only_" + s] += b["_only_" + s] and not b["_entry_only_" + s]
        c["branch"] += b["_branch"]
        c["divergence"] += b["_may_diverge"]
        c["blocked"] += b["_may_block"]
    return dict(c)


def classify(table):
    header, *rows = map(read, table.splitlines())
    stats = score(rows, panel(False))
    require(
        header["pin"] == LOCK
        and stats == header["summary"]
        and not stats["wrong"]
        and not stats["unknown"],
        "summary",
    )
    selected = {k: v[:26] for k, v in rows}
    aggregate = {k.rsplit("-", 1)[0]: v[26:] for k, v in rows}
    return {
        n: classes(g.values())
        for n, g in (("selected", selected), ("aggregate", aggregate))
    }


if __name__ == "__main__":
    p = P / "answers.jsonl"
    if len(sys.argv) == 2:
        table = compress(Path(sys.argv[1]))
        if not p.exists():
            with p.open("xb") as f:
                f.write(table)
        require(table.splitlines()[1:] == p.read_bytes().splitlines()[1:], "replay")
    print(classify(p.read_bytes()))
