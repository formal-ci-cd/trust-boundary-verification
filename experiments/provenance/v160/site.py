"""Scope the input-existence assumption to exactly the second upload."""

import json
import sys
from pathlib import Path

from control import OBJECTS, build, check, design, record, sha, verify, witness


def check_sites(binary, d, pin):
    original = json.loads((Path(__file__).parent / "control.json").read_bytes())
    check(original["plan"] == pin, "control revision")
    b = binary.resolve()
    d.mkdir()
    rows = {}
    for k, files, opts, expected in design():
        if opts:
            continue
        check(expected == original["rows"][k]["expected"], k)
        index = 3 if k.startswith("1") else 2
        site = f"source.yml:jobs.send.steps[{index}]"
        settings = json.loads(files["settings.json"])
        settings.update(assume_upload_input_at=[site], trace_upload_presence=True)
        files["settings.json"] = json.dumps(settings, sort_keys=True).encode()
        wd = d / k
        m = build(b, wd, files, False, ["--trace-pr-placement", "objects"])
        check(isinstance(m, dict), k)
        steps = m["upload_presence"]
        check(
            len(steps) == 2 and [x["source"] for x in steps if x["assumed"]] == [site],
            k,
        )
        ctl = verify(b, wd, OBJECTS, False)
        bdd = verify(b, wd, OBJECTS, True)
        row = {
            "expected": expected,
            "ctl": ctl,
            "bdd": bdd,
            "site": site,
            "model": sha((wd / "pair.smv").read_bytes()),
        }
        if ctl[2] == "1":
            row["trace"] = witness(wd, m)
        rows[k[:3]] = row
    record(d / "scoped.json", {"binary": sha(b.read_bytes()), "rows": rows})
    print([(k, r["ctl"], r["bdd"], r["expected"]) for k, r in rows.items()])
    check(
        len(rows) == 8
        and all(r["ctl"] == r["bdd"] == r["expected"] for r in rows.values()),
        "answer",
    )


if __name__ == "__main__":
    check_sites(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
