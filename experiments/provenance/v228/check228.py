"""Test the public single-property CLI using pinned, benign fixtures only."""

import resource
import shutil
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / k) for k in ["v225", "v226", "v191", "v212", "v213", "v189"]]
from grid import form
from grid import plan as grid
from measure191 import bind, material
from measure191 import plan as series
from observe import cases, encode, read, require, save, sha
from panel212 import material as parallel
from panel212 import plan as small
from scaling189 import named
from wider import larger

TARGET = "no_pr_object_restored"
RIGHT = TARGET + "_contents_write"


def population():
    width = read((V / "v212/rows.json").read_bytes()) | read(
        (V / "v213/rows.json").read_bytes()
    )
    for k, r in sorted((small() | larger()).items(), reverse=True):
        files = parallel(*r["args"])
        require({n: sha(v) for n, v in files.items()} == r["sha"], k)
        yield "parallel", k, files, {"restore": r["expected"][1]}, width[k]["sha"]
    prior = read((V / "v225/answers.json").read_bytes())
    prior.update(read((V / "v226/observations.json").read_bytes())["changed"])
    for k, files, e, tag in cases():
        if tag not in ("independent", "default"):
            continue
        require(all(prior[k]["answers"][n] == v for n, v in e.items()), "prior")
        yield tag, k, files, e, prior[k]["model"]
    fixed = read((V / "v226/observations.json").read_bytes())["after"]
    for k, r in grid().items():
        e = r["expected"]
        require(fixed[k]["answers"] == e, "after")
        yield (
            "prerequisite",
            k,
            form(*r["args"]),
            {"save": e["save"], "restore": e["can"], "write": e["write"]},
            None,
        )
    previous = dict(
        line.split("\t") for line in (V / "v191/answers.tsv").read_text().splitlines()
    )
    for k, r in series().items():
        if r["args"][0] not in {"RA", "TK", "SC", "RKA", "RTK", "SKC"}:
            continue
        labels = sorted(r["expected"])
        expected = dict(zip(labels, [x == "1" for x in previous[k]], strict=True))
        require(expected == r["expected"], k)
        yield "series", k, material(*r["args"]), expected, None


def manifest():
    p = {
        k: {
            "group": g,
            "inputs": {n: sha(v) for n, v in files.items()},
            "expected": expect,
            "model": digest,
        }
        for g, k, files, expect, digest in population()
    }
    require(
        Counter(v["group"] for v in p.values())
        == {
            "parallel": 28,
            "independent": 20,
            "default": 48,
            "prerequisite": 120,
            "series": 36,
        },
        "population",
    )
    return p


def setup(wd, b, item, audit):
    g, k, files, exp, pin = item
    if not audit:
        wd.mkdir()
        for name, blob in files.items():
            (wd / name).write_bytes(blob)
    require(all((wd / n).read_bytes() == v for n, v in files.items()), "input")
    args = [
        str(b),
        "compile",
        "source.yml",
        "reader.yml",
        "--scenario",
        "settings.json",
        "--trace-run-pair",
        "0:1",
        "--trace-pr-placement",
        "generations",
        "--output",
        "pair.smv",
    ]
    log = wd / "compile.log"
    if not audit:
        save(
            wd / "compile.json",
            {"command": args, **named.run_process(args, wd, log, limit=90)},
        )
    meta = read((wd / "compile.json").read_bytes())
    require(
        meta["command"] == args
        and meta["exit"] == 0
        and meta["log"] == sha(log.read_bytes()),
        "compiler",
    )
    raw = (wd / "pair.smv").read_bytes()
    require(pin is None or pin == sha(raw), "pinned model")
    blob = (wd / "pair.smv.map.json").read_bytes()
    m = read(blob)
    guard = "TRANS cancel_job = 0\n"
    if g == "prerequisite" and k.startswith("cancel-"):
        p = [j["id"] for j in m["ir"]["jobs"]].index("prepare")
        guard = f"TRANS cancel_job = (case pc_j{p} = waiting & !cancelled_j{p} : {p + 1}; TRUE : 0; esac)\n"
    if g == "series":
        tags, _ = bind(m, len(k.split("-")[0]) + 1)
    elif g == "parallel":
        tags = {"restore": TARGET}
    else:
        [o] = [o for o in m["objects"] if o["name"] == "bundle"]
        tags = {
            "save": "no_" + m["run_pair"]["artifact_queries"]["saves"][o["id"]],
            "restore": TARGET,
            "write": RIGHT,
        }
    require(tags.keys() == exp.keys(), "inventory")
    text = raw + guard.encode()
    if not audit:
        (wd / "check.smv").write_bytes(text)
        (wd / "check.smv.map.json").write_bytes(blob)
    require(
        (wd / "check.smv").read_bytes() == text
        and (wd / "check.smv.map.json").read_bytes() == blob,
        "changed",
    )
    return m, tags, sha(text), sha(blob)


def one(root, b, item, audit, end):
    g, k, *_ = item
    wd = root / k
    m, tags, model, mapping = setup(wd, b, item, audit)
    result = {"model": model, "count": len(tags), "answers": {}, "errors": {}, "ms": []}
    for name, prop in sorted(tags.items()):
        timeout = 1800 if g == "parallel" else 120
        log = wd / (name + ".log")
        out = wd / (name + ".json")
        receipt = wd / (name + ".run.json")
        args = [
            str(b),
            "verify",
            "check.smv",
            "--log",
            log.name,
            "--timeout",
            str(timeout),
            "--ctl-decision",
            prop,
        ]
        if not audit:
            require(time.time() + timeout + 20 < end, "budget")
            save(
                receipt,
                {
                    "command": args,
                    **named.run_process(args, wd, out, limit=timeout + 15),
                },
            )
        meta = read(receipt.read_bytes())
        require(
            meta["command"] == args and meta["log"] == sha(out.read_bytes()),
            "execution",
        )
        result["ms"].append(meta["elapsed_ms"])
        if meta["exit"] != 0 or meta["timeout"]:
            result["errors"][name] = out.read_text(errors="replace")[-140:]
            continue
        data = read(out.read_bytes())
        raw = log.read_text().rpartition("--- CTL decision ---\n")
        require(raw[1] and read(raw[2].encode()) == data, "json")
        require(
            data["model_sha256"] == model
            and data["map_sha256"] == mapping
            and data["property"] == prop
            and data["expression"] == m["properties"][prop],
            "binding",
        )
        require(
            data["status"] == "completed-with-unknown-coverage"
            and data["diagnostics"] == m["ir"]["diagnostics"]
            and [v["code"] for v in data["diagnostics"]] == ["cache-inventory-closed"],
            "scope",
        )
        require(
            all(
                data[x] is True
                for x in [
                    "total",
                    "initial_states_nonempty",
                    "ctl_initial_states_nonempty",
                ]
            )
            and type(data["formula_value"]) is bool,
            "guards",
        )
        result["answers"][name] = not data["formula_value"]
    return result


def summarize(rows, ref):
    require(rows.keys() == ref.keys(), "keys")
    summary = {}
    for k, r in rows.items():
        e = ref[k]["expected"]
        c = summary.setdefault(ref[k]["group"], Counter())
        require(
            r["answers"].keys() | r["errors"].keys() == e.keys()
            and not r["answers"].keys() & r["errors"].keys(),
            "missing result",
        )
        c["inputs"] += 1
        c["planned"] += len(e)
        c["unknown"] += len(r["errors"])
        c["accepted"] += len(r["answers"])
        c["different"] += sum(v != e[n] for n, v in r["answers"].items())
        c["all_match"] += r["answers"] == e
    return summary


def main(d, b, end, audit, pilot):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    ref = manifest()
    require(
        sha(encode(ref))
        == "e85cf4fe7b49e231c5ef96b1bd73bab6a05c5333e95c37fa3c32bde086923c38",
        "pinned plan",
    )
    items = list(population())
    if pilot:
        keys = [
            "03-same",
            "v224-13",
            "NC-1-success-1-default",
            "cancel-cancelled-eq",
            "RA-success-1",
        ]
        items = [x for x in items if x[1] in keys]
        ref = {k: ref[k] for k in keys}
    if not audit:
        d.mkdir()
    rows = {}
    with ThreadPoolExecutor(10) as pool:
        tasks = {pool.submit(one, d, b, x, audit, end): x[1] for x in items}
        for f in as_completed(tasks):
            k = tasks[f]
            r = rows[k] = f.result()
            if not audit and (len(rows) % 20 == 0 or r["errors"]):
                print(k, len(rows), list(r["errors"].items())[:1], flush=True)
    for n, val in [
        ("rows", rows),
        ("summary", summarize(rows, ref)),
        (
            "tools",
            {
                "binary": sha(b.read_bytes()),
                "checker": sha(Path(shutil.which("NuSMV")).read_bytes()),
                "plan": sha(encode(ref)),
            },
        ),
    ]:
        if not audit:
            save(d / (n + ".json"), val)
        require(read((d / (n + ".json")).read_bytes()) == val, "replay")
    print(summarize(rows, ref))


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]).resolve(),
        int(sys.argv[3]),
        "--audit" in sys.argv,
        "--pilot" in sys.argv,
    )
