"""Recover checked decisions even if the shared cutoff prevents later starts."""

import shutil
import sys
from collections import Counter
from pathlib import Path

from solve261 import PIN, case, design, dump, encode, prepare, read, require, sha


def audit(source, binary, out, legacy=False):
    ref = design()
    require(sha(encode(ref)) == PIN, "design")

    def stamp():
        return {
            "binary": sha(binary.read_bytes()),
            "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
        }

    tools = stamp()
    rows = {}
    for key, v in ref.items():
        root = source / key
        if (root / "run.json").is_file():
            rows[key] = case(root, binary, v, 0, True)
        elif legacy and not (root / "answer.log").exists():
            # The first runner raised after writing probe.smv but before launching NuSMV.
            identity, _, _ = prepare(root, binary, v, True)
            rows[key] = {**identity, "unknown": "not-started"}
        else:
            raise ValueError((key, "missing resource log or still running"))
    require(tools == stamp(), "tools")
    report = {"pin": PIN, "meta": tools, "rows": rows}
    if (source / "results.json").exists():
        require(report == read((source / "results.json").read_bytes()), "combined")
    if not out.exists():
        dump(out, report)
    require(read(out.read_bytes()) == report, "unchanged")
    return report


def score(d):
    ref = design()
    rows = d["rows"]
    v = Path(__file__).resolve().parents[1]
    short = read((v / "v263/results.json").read_bytes())
    long = read((v / "v266/results.json").read_bytes())
    require(
        short["pin"] == long["pin"] == PIN
        and short["meta"] == long["meta"] == d["meta"],
        "controls",
    )
    same = short["groups"]["skip"]
    require(same.keys() == ref.keys(), "fixed order")
    require(
        rows.keys() == ref.keys() and d["pin"] == sha(encode(ref)) == PIN, "registry"
    )
    for k, r in rows.items():
        require(all(r[t] == same[k][t] for t in ("model", "probe")), (k, "source"))
        if "unknown" in r:
            require("answers" not in r, k)
        else:
            control = same[k] if "answers" in same[k] else long["rows"][k]
            require(r["answers"] == ref[k]["expected"] == control["answers"], k)
    print(Counter(r.get("unknown", "ok") for r in rows.values()))
    for tag in ("atomic", "split"):
        print(
            tag,
            Counter(r.get("unknown", "ok") for k, r in rows.items() if k.endswith(tag)),
        )
    valid = [r for r in rows.values() if "answers" in r]
    print(
        "queries",
        len(valid) * 13,
        "max completed seconds",
        max(r["ms"] for r in valid) / 1000 if valid else None,
    )
    print("limits", Counter(r["limit"] for r in rows.values() if "limit" in r))


if __name__ == "__main__":
    if len(sys.argv) == 1:
        score(read(Path(__file__).with_name("results.json").read_bytes()))
    else:
        score(
            audit(
                Path(sys.argv[1]),
                Path(sys.argv[2]).resolve(),
                Path(sys.argv[3]),
                "--recover-expired-run" in sys.argv,
            )
        )
