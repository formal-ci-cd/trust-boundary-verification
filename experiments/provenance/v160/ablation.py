"""Paired comparison on the pinned, synthetic artifact cohort only."""

import json
import sys
import tempfile
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v155"))
from reference155 import REFERENCE, check, corpus, record, sha
from replay155 import OBJECTS, build, verify, witness
from score155 import decode


def run(binary, archive, labels, prior, d):
    check(sha(labels.read_bytes()) == REFERENCE, "pin")
    cases = corpus(archive)
    gold = json.loads(labels.read_bytes())
    b = binary.resolve()
    check(
        sha(b.read_bytes())
        == json.loads((prior / "summary.json").read_bytes())["binary"],
        "same compiler",
    )
    old = dict(map(json.loads, (prior / "trials.jsonl").read_bytes().splitlines()))
    check(old.keys() == cases.keys() == gold.keys(), "keys")
    keys = sorted(k for k, r in gold.items() if "--assume-upload-input" in r["flags"])
    check(
        len(keys) == 2336 and all(gold[k]["media"] == "Artifact" for k in keys),
        "selection",
    )
    d.mkdir()

    def one(k):
        raw, flags, *_ = cases[k]
        check(
            old[k]["bdd"] == old[k]["ctl"] == gold[k]["expected"]
            and list(flags) == gold[k]["flags"],
            k,
        )
        opts = list(flags)
        opts.remove("--assume-upload-input")
        files = dict(
            zip(("source.yml", "reader.yml", "settings.json"), raw, strict=True)
        )
        row = {
            "before": old[k]["ctl"],
            "after": "????",
            "generator": gold[k]["generator"],
            "flags": opts,
        }
        with tempfile.TemporaryDirectory(dir=d) as tmp:
            wd = Path(tmp) / k
            m = build(b, wd, files, False, ["--trace-pr-placement", "objects", *opts])
            if isinstance(m, dict):
                check(
                    not any(
                        x["code"] == "assumed-upload-input"
                        for x in m["ir"]["diagnostics"]
                    ),
                    k,
                )
                row["model"] = sha((wd / "pair.smv").read_bytes())
                row["same_smv"] = row["model"] == old[k]["model"]
                row["ctl"] = verify(b, wd, OBJECTS, False)
                row["bdd"] = verify(b, wd, OBJECTS, True)
                if "?" not in row["ctl"] and row["ctl"] == row["bdd"] == decode(
                    (wd / "fast.log").read_text()
                ):
                    row["after"] = row["ctl"]
                    if row["after"][2] == "1":
                        row["trace"] = witness(wd, m)
            else:
                row["rejected"] = m
            with zipfile.ZipFile(
                d / (k + ".zip"), "x", compression=zipfile.ZIP_DEFLATED, compresslevel=2
            ) as z:
                for f in sorted(wd.iterdir()):
                    z.write(f, f.name)
            row["archive"] = sha((d / (k + ".zip")).read_bytes())
            return row

    with ThreadPoolExecutor(5) as pool, (d / "rows.jsonl").open("x") as stream:
        for i, (k, row) in enumerate(zip(keys, pool.map(one, keys), strict=True), 1):
            stream.write(json.dumps([k, row]) + "\n")
            if i % 250 == 0:
                print(i, flush=True)
    summarize(d)


def summarize(d):
    rows = dict(map(json.loads, (d / "rows.jsonl").read_bytes().splitlines()))
    check(len(rows) == 2336, "count")
    out = {
        "n": len(rows),
        "same_smv": sum(x.get("same_smv", False) for x in rows.values()),
        "traces": sum("trace" in x for x in rows.values()),
        "transitions": Counter(x["before"] + "-" + x["after"] for x in rows.values()),
        "by_source": Counter(
            x["generator"] + " " + x["before"][2] + "-" + x["after"][2]
            for x in rows.values()
        ),
    }
    print(out)
    record(d / "results.json", out)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
