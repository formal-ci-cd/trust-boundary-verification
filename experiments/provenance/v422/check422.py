"""Run every existing query through a fresh public CLI invocation, preserving witness evidence."""

import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v410"))
from select410 import (
    NAMES,
    SOLVER,
    digest,
    dump,
    encode,
    read,
    receipt,
    require,
    run,
    setup,
)

PINS = [(D / "compiler.sha256").read_text().strip(), SOLVER]


def one(d, b, k, sample, prior, audit):
    y, config, model, mapping = sample
    if not audit:
        d.mkdir()
        for n, v in y.items():
            (d / n).write_bytes(v)

    def call(tag, args):
        cmd = [str(b), *args]
        p = d / (tag + ".json")
        if not audit:
            dump(p, run(cmd, d, tag))
        info = read(p.read_bytes())
        require(info["cmd"] == cmd and info["code"] == 0, (k, tag, info["code"]))

    call(
        "compile",
        [
            "compile",
            "source.yml",
            "reader.yml",
            "--scenario",
            "settings.json",
            "--output",
            "pair.smv",
        ],
    )
    meta = (d / "pair.smv.map.json").read_bytes()
    require(
        digest((d / "pair.smv").read_bytes()) == model
        and digest(meta) == mapping
        and all((d / n).read_bytes() == v for n, v in y.items()),
        "inputs",
    )
    m = read(meta)
    call(
        "full",
        [
            "verify",
            "pair.smv",
            "--job-order",
            "--monolithic",
            "--large-bdd-tables",
            "--log",
            "raw.log",
            "--timeout",
            "300",
        ],
    )
    r = read((d / "full.log").read_bytes())
    log = (d / "raw.log").read_bytes()
    require(
        r["status"] == "completed-with-unknown-coverage"
        and r["initial_states_nonempty"] is True
        and r["ctl_initial_states_nonempty"] is True
        and "selected_properties" not in r
        and "completions" in r
        and b"No deadlock state exists" in log,
        "probes",
    )
    require(
        b" -mono -source " in log
        and log.count(b"TBV_BDD_CHECKS_FINISHED") == 1
        and all(
            log.count(x + b": 4194304") == 2
            for x in (
                b"Hard limit for cache size",
                b"Limit for fast unique table growth",
            )
        ),
        "effective settings",
    )
    stamp = digest(encode(r["properties"]))
    require(
        stamp == prior["answers"] and len(r["properties"]) == prior["properties"],
        (k, "properties"),
    )
    neg = Counter(p["expression"] for p in r["properties"] if not p["value"])
    require(
        neg == Counter(w["property"] for w in r["witnesses"])
        and all(w["states"] for w in r["witnesses"]),
        "traces",
    )
    out = {}
    for n in NAMES[:2]:
        body = m["properties"][n]
        require(neg[body] == config["expected"][n], "forecast")
        if neg[body]:
            [w] = [w for w in r["witnesses"] if w["property"] == body]
            out[n] = receipt(m, w["states"], n == NAMES[1])
    return {"log": digest(log), "answers": stamp, "proof": out, "seconds": r["seconds"]}


def check(out, group):
    data, ids, prior = setup(group)
    require(out["tools"] == PINS and sorted(out["rows"]) == ids, "coverage")
    totals = Counter()
    for k, r in out["rows"].items():
        require(
            r["answers"] == prior[k]["answers"]
            and r["seconds"] > 0
            and len(bytes.fromhex(r["log"])) == 32,
            "evidence",
        )
        require(
            set(r["proof"]) == {n for n in NAMES[:2] if data[k][1]["expected"][n]},
            "receipts",
        )
        for n, (obj, a, step, who, perm, save, take) in r["proof"].items():
            require(
                obj.startswith("object_")
                and a != who
                and step > 0
                and 0 < save < take
                and (n == NAMES[0] or perm == "write"),
                "proof",
            )
        totals.update(
            models=1,
            properties=prior[k]["properties"],
            negative=prior[k]["negative"],
            paths=len(r["proof"]),
        )
    print(group, dict(totals), flush=True)
    return totals


def main(root, b, group, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def tools():
        return [digest(f.read_bytes()) for f in (b, Path(shutil.which("NuSMV")))]

    require(tools() == PINS and group in ("pilot", "rest"), "version")
    if group == "rest":
        check(read((root / "pilot/results.json").read_bytes()), "pilot")
    d = root / group
    if not audit:
        d.mkdir()
    data, ids, prior = setup(group)

    def job(k):
        return k, one(d / k, b, k, data[k], prior[k], audit)

    with ThreadPoolExecutor(4) as pool:
        rows = dict(pool.map(job, ids))
    out = {"tools": tools(), "rows": rows}
    check(out, group)
    if not audit:
        dump(d / "results.json", out)
    require(read((d / "results.json").read_bytes()) == out, "roundtrip")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        main(
            Path(sys.argv[1]),
            Path(sys.argv[2]).resolve(),
            sys.argv[3],
            "--audit" in sys.argv,
        )
    else:
        print(
            sum(
                (
                    check(read((D / (g + ".json")).read_bytes()), g)
                    for g in ("pilot", "rest")
                ),
                Counter(),
            )
        )
