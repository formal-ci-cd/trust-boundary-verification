"""Enumerate a closed two-writer experiment without looking at model outputs."""

import json
import sys
from collections import Counter
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v157"))
import orders
from orders import digest, need


def key(x):
    return digest(json.dumps(x, sort_keys=True, separators=(",", ":")).encode())


def routes(order, condition, oa, ob, ca, cb, w):
    paths = []
    for first, second in ["ab", "ba"] if order == "free" else [order]:
        overwrite = {"a": oa, "b": ob}[second]
        keep = {"a": ca, "b": cb}[second]
        for removed in [False, True] if overwrite else [None]:
            success = bool(removed or keep)
            stored = second if removed else first
            accepts = condition == "all" or (condition == "success") == success
            paths.append(
                {
                    "first": first,
                    "second": second,
                    "remove": removed,
                    "success": success,
                    "stored": stored,
                    "receive": accepts,
                    "write": accepts and w,
                }
            )
    return paths


def partition(paths):
    def kinds(t):
        return {p["receive"] for p in t}

    per_first = [kinds([p for p in paths if p["first"] == f]) for f in "ab"]
    return {
        "via_y": True in kinds(paths),
        "via_z": False in kinds(paths),
        "write": any(p["write"] for p in paths),
        "fork_y_z": any(len(s) == 2 for s in per_first),
        "d_fork": False,
        "separate": len(kinds(paths)) == 2 and all(len(s) < 2 for s in per_first),
    }


def design():
    out = {}
    for name, r in orders.freeze().items():
        uid = key(
            [
                *[r["files"][n] for n in ["source.yml", "reader.yml", "settings.json"]],
                True,
                "external_pr",
            ]
        )
        paths = routes(*r["v"])
        need(uid not in out, "key")
        out[uid] = {
            "name": name,
            "args": r["v"],
            "paths": paths,
            "answers": partition(paths),
        }
    need(len(out) == 288, "registry")
    return out


if __name__ == "__main__":
    d = design()
    print(key(d), sum(len(r["paths"]) for r in d.values()))
    print(
        Counter(
            (r["args"][0], r["answers"]["fork_y_z"], r["answers"]["separate"])
            for r in d.values()
        )
    )
