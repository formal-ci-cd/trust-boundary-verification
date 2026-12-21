"""Match every old and new model, map, and staged answer. Retain mismatches as failures."""

import json
import sys
from pathlib import Path

from fixtures156 import digest, dump, need

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v155"))
from score155 import decode


def read(d):
    r = json.loads((d / "run.json").read_text())
    data = (d / "rows.jsonl").read_bytes()
    need(digest(data) == r["rows"], "rows")
    entries = data.splitlines()
    items = dict(map(json.loads, entries))
    need(len(items) == len(entries) == 4960, "cohort")
    return r, items


def audit(old, new):
    a, first = read(old)
    b, second = read(new)
    need(
        a["solver"] == b["solver"]
        and a["reference"] == b["reference"]
        and first.keys() == second.keys(),
        "conditions",
    )
    n = 0
    for key, r in first.items():
        s = second[key]
        for token in ["model", "bdd", "ctl", "witness"]:
            need(r.get(token) == s.get(token), key + token)
        for path in (
            "source.yml",
            "reader.yml",
            "settings.json",
            "pair.smv",
            "pair.smv.map.json",
        ):
            need(
                r["evidence"][path]
                == s["evidence"][path]
                == digest((new / key / path).read_bytes()),
                key + path,
            )
        log = (new / key / "fast.log").read_bytes()
        need(
            s["evidence"]["fast.log"] == digest(log)
            and decode(log.decode()) == r["bdd"],
            "answer",
        )
        n += int("ctl" in r)
    return {
        "n": len(first),
        "full": n,
        "old": a["binary"],
        "new": b["binary"],
        "solver": a["solver"],
        "labels": a["reference"],
    }


if __name__ == "__main__":
    result = audit(*map(Path, sys.argv[1:3]))
    print(result)
    if len(sys.argv) > 3:
        dump(Path(sys.argv[3]), result)
