"""Measure rejected fixed inputs before attempting to complete the same frozen state sequence."""

import json
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from itertools import repeat
from pathlib import Path
from tempfile import TemporaryDirectory

D = Path(__file__).resolve().parent
sys.path[:0] = [str(D.parent / n) for n in ("v428", "v264")]
from paths428 import SOLVER, dump, normalize, read, require, rows, sha
from replay427 import run_process, xml
from traces264 import complete_log, completion, frames

ARMS = ["all", "some", "standard", "ag", "tables"]


def inputs(stage):
    if stage in ("pilot", "rest"):
        return {
            k: (
                stage,
                m,
                p,
                list(
                    zip(
                        ARMS,
                        [0, 0, 1, 1, 2],
                        ["all.out", "some.out", "standard.out", "ag.out", "raw.log"],
                        pins,
                        strict=True,
                    )
                ),
            )
            for k, (m, p, _, pins) in rows(stage).items()
        }
    require(stage == "scale", "stage")
    return {
        k: (g, r["model"], r["map"], [("scale", 3, "solver.log", r["log"])])
        for g in ("pilot", "middle", "large")
        for k, r in read((D.parent / f"v416/{g}.json").read_bytes())["rows"].items()
    }


def replay(d, model, m, xs, us):
    (d / "all.smv").write_bytes(model)
    xml(d / "fixed.xml", xs, us)

    def execute(name, body):
        path = d / (name + ".txt")
        path.write_bytes(body)
        log = d / (name + ".log")
        z = run_process(["NuSMV", "-int"], d, log, path, limit=180)
        text = log.read_text()
        require(
            z["exit"] == 0
            and not z["timeout"]
            and "Trace is stored at 1 index" in text,
            "solver",
        )
        return text, z["log"]

    txt, h = execute(
        "raw",
        b"read_model -i all.smv\ngo_bmc\nread_trace fixed.xml\nexecute_traces -e sat 1\nquit -x\n",
    )
    if "Trace 1 execution completed successfully." in txt:
        require(
            f"{len(us)} steps performed." in txt and "execution failed" not in txt,
            "steps",
        )
        return [len(us), h, None, {}]
    require("Trace execution failed!" in txt and us, "failure mode")
    xml(d / "partial.xml", xs, [{} for _ in us])
    text, h2 = execute("restore", completion("partial"))
    complete_log(text, len(xs))
    states, actions = frames((d / "partial-full.xml").read_bytes(), m, True)
    require(states == xs and actions != us and len(actions) == len(us), "same states")
    changes = Counter(
        n for old, new in zip(us, actions, strict=True) for n in old if old[n] != new[n]
    )
    return [len(us), h, h2, dict(changes)]


def one(root, dirs, item):
    k, (stage, model, mapping, archives) = item
    records = {}
    paths = {}
    for name, i, filename, pin in archives:
        d = dirs[i] / stage / k
        raw = (d / "pair.smv").read_bytes()
        meta = (d / "pair.smv.map.json").read_bytes()
        txt = (d / filename).read_bytes()
        require([sha(raw), sha(meta), sha(txt)] == [model, mapping, pin], "archive")
        m = read(meta)
        [_, payload] = txt.split(b"--- verification summary ---\n")
        r = read(payload)
        require(r["status"] == "completed-with-unknown-coverage", "domain")
        targets = {q: n for n, q in m["properties"].items()}
        bad = {targets[p["expression"]] for p in r["properties"] if not p["value"]}
        a = paths[name] = {}
        for w in r["witnesses"]:
            n = targets[w["property"]]
            require(n not in a and n in bad, "identity")
            xs, us, _ = normalize(
                w["states"], m, allow_initial=n == "no_pr_placement_context"
            )
            h = sha(
                json.dumps([xs, us], sort_keys=True, separators=(",", ":")).encode()
            )
            if h not in records:
                with TemporaryDirectory(dir=root) as tmp:
                    records[h] = replay(Path(tmp), raw, m, xs, us)
            a[n] = h
        require(a.keys() == bad, "coverage")
    return k, {"cases": paths, "trials": records}


def verify(stage, out):
    ref = inputs(stage)
    require(out.keys() == ref.keys(), "scope")
    totals = Counter()
    for k, r in out.items():
        require(
            set(r["cases"]) == {arm[0] for arm in ref[k][3]}
            and {v for t in r["cases"].values() for v in t.values()}
            == set(r["trials"]),
            "keys",
        )
        for tag, paths in r["cases"].items():
            for h in paths.values():
                count, raw, sat, changes = r["trials"][h]
                require(
                    count >= 0
                    and len(bytes.fromhex(h)) == len(bytes.fromhex(raw)) == 32,
                    "log",
                )
                totals[tag] += 1
                totals[tag + "_initial"] += int(count == 0)
                if sat is not None:
                    require(
                        count and changes and len(bytes.fromhex(sat)) == 32, "recovery"
                    )
                    totals[tag + "_rejected"] += 1
                    totals[tag + "_actor"] += int("actor" in changes)
                else:
                    require(not changes, "unchanged")
        totals["unique"] += len(r["trials"])
    print(stage, dict(totals), flush=True)
    return totals


def main(root, stage, dirs):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    require(sha(Path(shutil.which("NuSMV")).read_bytes()) == SOLVER, "tool")
    if stage != "pilot":
        verify("pilot", read((root / "pilot/results.json").read_bytes()))
    d = root / stage
    d.mkdir()
    out = {}
    with ProcessPoolExecutor(12) as workers:
        for k, v in workers.map(one, repeat(d), repeat(dirs), inputs(stage).items()):
            out[k] = v
            if len(out) % 100 == 0:
                print(len(out), flush=True)
    verify(stage, out)
    dump(d / "results.json", out)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        main(Path(sys.argv[1]), sys.argv[2], list(map(Path, sys.argv[3:])))
    else:
        import gzip

        print(
            sum(
                (
                    verify(
                        g, read(gzip.decompress((D / (g + ".json.gz")).read_bytes()))
                    )
                    for g in ("pilot", "rest", "scale")
                ),
                Counter(),
            )
        )
