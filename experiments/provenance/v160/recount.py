"""Recount all ablation pairs from the two sets of saved evidence."""

import json
import re
import sys
import zipfile
from pathlib import Path

from ablation import OBJECTS, REFERENCE, check, decode, sha, witness


def recount(prior, d):
    check(
        json.loads((prior / "summary.json").read_bytes())["reference"] == REFERENCE,
        "reference",
    )
    old = dict(map(json.loads, (prior / "trials.jsonl").read_bytes().splitlines()))
    lines = (d / "rows.jsonl").read_bytes().splitlines()
    rows = dict(map(json.loads, lines))
    check(len(old) == 4960 and len(rows) == len(lines) == 2336, "count")
    check({p.stem for p in d.glob("*.zip")} == rows.keys(), "cohort")
    for k, r in rows.items():
        base = prior / (k + ".zip")
        new = d / (k + ".zip")
        check(
            sha(base.read_bytes()) == old[k]["archive"]
            and sha(new.read_bytes()) == r["archive"],
            k,
        )
        with zipfile.ZipFile(base) as a, zipfile.ZipFile(new) as b:
            for n in ("source.yml", "reader.yml", "settings.json"):
                check(a.read(n) == b.read(n), k)
            args = json.loads(a.read("cmd.json"))["args"]
            args.remove("--assume-upload-input")
            check(args == json.loads(b.read("cmd.json"))["args"], k)
            check(r["before"] == old[k]["ctl"] == old[k]["bdd"], k)
            check(
                sha(b.read("pair.smv")) == r["model"]
                and r["same_smv"] == (r["model"] == old[k]["model"]),
                k,
            )
            m = json.loads(b.read("pair.smv.map.json"))
            check(
                "assumed-upload-input"
                not in [x["code"] for x in m["ir"]["diagnostics"]],
                k,
            )
            ctl = b.read("ctl.log").decode()
            check(
                "No deadlock state exists" in ctl
                and re.search(r"^-- specification FALSE\s+is false", ctl, re.MULTILINE),
                k,
            )
            result = ""
            for name in OBJECTS:
                [ans] = re.findall(
                    r"^-- specification AG !" + name + r"\s+is (true|false)\s*$",
                    ctl,
                    re.MULTILINE,
                )
                result += "0" if ans == "true" else "1"
            check(
                result
                == r["after"]
                == r["bdd"]
                == r["ctl"]
                == decode(b.read("fast.log").decode()),
                k,
            )
            if result[2] == "1":
                check(witness(zipfile.Path(b), m) == r["trace"], k)
    print("verified", len(rows))


if __name__ == "__main__":
    recount(*map(Path, sys.argv[1:]))
