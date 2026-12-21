"""Only the pinned teaching ZIP goes to compile + verify. No OSS inputs."""

import argparse
import json
import runpy
import shutil
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from reference155 import REFERENCE, V, check, corpus, record, sha

study = runpy.run_path(str(V / "v154/study.py"))
OBJECTS, build, verify = (study[k] for k in ("OBJECTS", "build", "verify"))


def witness(d, m):
    traces = json.loads((d / "ctl.json").read_bytes())["witnesses"]
    [t] = [t for t in traces if t["property"] == "AG !pr_object_restored"]
    cond = t["observed_conditions"]
    check(cond["run0.fork"] == "true" and cond["run0.event"] == "pull_request", "fork")
    history = m["run_pair"]["object_restorations"]
    states = [x["values"] for x in t["states"]]
    for r in m["object_receipts"]:
        flag = history.get(r["received"])
        if not flag or states[-1][flag] != "TRUE":
            continue
        index = next(i for i, s in enumerate(states) if s[flag] == "TRUE")
        check(index > 0 and states[index - 1][flag] == "FALSE", "edge")
        key = r["object"]
        check(
            states[index - 1][key] == "TRUE"
            and states[index - 1][key + "_untrusted"] == "TRUE"
            and all(states[index][r[x]] == "TRUE" for x in ("received", "untrusted")),
            "same object",
        )
        start = next(i for i, s in enumerate(states) if s[key] == "TRUE")
        check(0 < start < index, "order")
        return [key, start + 1, index + 1, r["job"], r["step"]]
    raise ValueError("no matching receipt")


def run(a):
    check(sha(a.labels.read_bytes()) == REFERENCE, "reference")
    labels = json.loads(a.labels.read_bytes())
    items = corpus(a.archive)
    check(items.keys() == labels.keys(), "cohort")
    binary = a.binary.resolve()
    a.dest.mkdir()
    rows = {}

    def one(key):
        raw, flags, _, _ = items[key]
        label = labels[key]
        check(
            list(flags) == label["flags"] and list(map(sha, raw)) == label["hashes"],
            key,
        )
        files = dict(
            zip(("source.yml", "reader.yml", "settings.json"), raw, strict=True)
        )
        d = a.dest / key
        opts = ["--trace-pr-placement", "objects", *flags]
        m = build(binary, d, files, False, opts)
        if isinstance(m, str):
            return {"rejected": m}
        check(m["primary_property"] == "no_pr_object_restored", "primary")
        bdd = verify(binary, d, OBJECTS, True)
        r = {"bdd": bdd, "model": sha((d / "pair.smv").read_bytes())}
        if label["ctl"] or bdd != label["expected"]:
            r["ctl"] = verify(binary, d, OBJECTS, False)
            if r["ctl"][2] == "1":
                r["witness"] = witness(d, m)
        r["evidence"] = {
            p.name: sha(p.read_bytes()) for p in d.iterdir() if p.is_file()
        }
        return r

    keys = sorted(items)
    with (
        ThreadPoolExecutor(a.workers) as pool,
        (a.dest / "rows.jsonl").open("x") as log,
    ):
        for key, r in zip(keys, pool.map(one, keys), strict=True):
            rows[key] = r
            log.write(json.dumps([key, r], sort_keys=True) + "\n")
            if len(rows) % 500 == 0:
                log.flush()
                print(len(rows), flush=True)
    record(
        a.dest / "run.json",
        {
            "binary": sha(binary.read_bytes()),
            "reference": REFERENCE,
            "rows": sha((a.dest / "rows.jsonl").read_bytes()),
            "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
        },
    )
    print(
        Counter(
            (labels[k]["expected"], v.get("bdd", v.get("rejected")))
            for k, v in rows.items()
        )
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    for key in ["binary", "archive", "labels", "dest"]:
        cli.add_argument(key, type=Path)
    cli.add_argument("--workers", type=int, default=4)
    run(cli.parse_args())
