"""Archive observed answers, including relabellings; never fill a missing observation."""

import json
import string
import sys
from collections import Counter
from pathlib import Path

from check280 import PIN, encode, panel, read, require, score, sha
from explicit import compare, decode, graph

P = Path(__file__).parent
CHARS = string.ascii_letters + string.digits + "-_"


def table(raw):
    doc = read(raw)
    require(doc["pin"] == PIN, "registry")
    words = sorted(
        {
            v
            for r in doc["rows"].values()
            if "answers" in r
            for v in [r["aggregate"], *r["answers"]]
        }
    )
    require(
        len(words) <= len(CHARS)
        and all(len(w) == 13 and set(w) <= {"0", "1"} for w in words),
        "words",
    )
    d = dict(zip(CHARS[: len(words)], words, strict=True))
    code = {w: k for k, w in d.items()}
    meta = {"meta": doc["meta"], "raw": sha(raw), "pin": PIN, "words": d}
    lines = [json.dumps(meta, sort_keys=True)]
    for key, r in sorted(doc["rows"].items()):
        payload = (
            [key, None, r["unknown"]]
            if "unknown" in r
            else [key, "".join(code[x] for x in [r["aggregate"], *r["answers"]])]
        )
        lines.append(json.dumps(payload, separators=(",", ":")))
    return ("\n".join(lines) + "\n").encode()


def unpack(data):
    header, *body = data.splitlines()
    h = read(header)
    require(h["pin"] == PIN, "panel pin")
    records = {}
    for line in body:
        k, s, *rest = read(line)
        require(k not in records, k)
        if s is None:
            [reason] = rest
            records[k] = {"unknown": reason}
        else:
            require(len(s) == 9 and not rest, "columns")
            agg, *rows = [h["words"][i] for i in s]
            records[k] = {"aggregate": agg, "answers": rows}
    return records


def recount(data):
    ref = panel()
    require(sha(encode(ref)) == PIN, "pin")
    rows = unpack(data)
    base = score(ref, rows)
    stats = {}
    for split in (False, True):
        c = Counter()
        for k, r in ref.items():
            mask, types, mode = r["args"]
            if mode != split or r["control"] or "unknown" in rows[k]:
                continue
            g, n, e = graph(types, decode(mask, 4), split)
            if k not in base["disagree"]:
                compare(k, g, rows[k]["answers"], c)
            c["max_states"] = max(n, c["max_states"])
            c["max_edges"] = max(e, c["max_edges"])
        stats["split" if split else "atomic"] = dict(c)
    delta = Counter()
    examples = {}
    for k, r in sorted(ref.items()):
        if r["control"] or not k.endswith("-a"):
            continue
        a = rows[k]
        b = rows[k[:-1] + "s"]
        if "unknown" in a or "unknown" in b:
            continue
        delta["pairs"] += 1
        u, v = a["answers"], b["answers"]
        delta["changed_models"] += u != v
        gains = []
        for j, (x, y) in enumerate(zip(u, v, strict=True)):
            delta["changed_paths"] += x != y
            for i, (left, right) in enumerate(zip(x, y, strict=True)):
                if left > right:
                    delta["lost_" + str(i)] += 1
                if left < right:
                    delta["gained_" + str(i)] += 1
            if x[6] < y[6]:
                kind = (
                    "new_restore"
                    if x[1] < y[1]
                    else "new_no"
                    if x[5] < y[5]
                    else "already_both"
                )
                delta[kind] += 1
                gains.append(j)
                if kind not in examples:
                    examples[kind] = [k, j, x, y]
        if gains:
            delta["fork_models"] += 1
            if all(x[:3] == y[:3] for x, y in zip(u, v, strict=True)):
                delta["fork_same_first_three"] += 1
    return {
        "data": sha(data),
        "trial": base,
        "graph": stats,
        "delta": dict(delta),
        "examples": examples,
    }


if __name__ == "__main__":
    path = P / "answers.jsonl"
    result = P / "recount.json"
    if len(sys.argv) > 1:
        data = table(Path(sys.argv[1]).read_bytes())
        if len(sys.argv) == 3:
            p = Path(sys.argv[2])
            p.mkdir()
            path = p / path.name
            result = p / result.name
            path.write_bytes(data)
            result.write_bytes(encode(recount(data)))
        require(path.read_bytes() == data, "observations")
    summary = recount(path.read_bytes())
    require(result.read_bytes() == encode(summary), "summary")
    print(summary["delta"])
