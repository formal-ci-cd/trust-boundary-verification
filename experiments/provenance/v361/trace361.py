"""Check the original step and line after lowering explicit and implicit waits."""

import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from waits361 import KINDS, V, digest, dump, p, read, require, variants

sys.path[:0] = [str(V / "v353"), str(V / "v344")]
import observe344 as legacy
import public353 as public


def examples():
    data = read((V / "v361/results.json").read_bytes())
    for key, r in p.stimuli().items():
        layout, soft, perms = key.split("-")
        for kind, y in variants(key):
            if perms != "01" or soft not in (
                "10" * (len(layout) // 2) + "1" * (len(layout) % 2),
                "0" * len(layout),
            ):
                continue
            _, m, smv = data["forms"][key][kind]
            case = (y, {**r, "inputs": {k: digest(v) for k, v in y.items()}}, smv, m)
            yield key + "-" + kind, case


def check(result):
    base = read((V / "v361/results.json").read_bytes())
    require(
        result["binary"] == base["binary"]
        and result["solver"] == p.SOLVER
        and result["view"]
        == digest((V.parents[1] / "tools/visualizer/model.py").read_bytes()),
        "tools",
    )
    prev = legacy.registry()
    require(
        legacy.sha(legacy.encode(prev)) == legacy.PIN
        and prev.keys() == result["control"].keys(),
        "control input",
    )
    for k, r in result["control"].items():
        if k == "sync-composite":
            require("呼出しid" in r.get("rejection", ""), k)
        elif prev[k]["sequential"] or k == "before":
            require(r.get("receipt") == [True, False], k)
        elif k in ("two", "two-reverse", "parallel"):
            require(r.get("receipt") == [True, True], k)
        else:
            require("unsupported-step-scheduling" in r.get("rejection", ""), k)
    rows = result["traces"]
    cases = dict(examples())
    require(len(cases) == 66 and rows.keys() == cases.keys(), "samples")
    counts = {k: Counter() for k in KINDS}
    for key, (model, meta, log, classes, obs) in rows.items():
        _, r, smv, m = cases[key]
        exp = {
            "boundary_outcome_" + t: public.expected(r["expected"], t)
            for t in ("saved", "sent")
        }
        require(
            (model, meta) == (smv, m)
            and len(bytes.fromhex(log)) == 32
            and digest(public.encode(exp)) == classes,
            key,
        )
        require(
            obs["actions"] >= obs["paths"] > 0
            and obs["paths"] >= obs["nonascending"] >= 0
            and obs["paths"] >= obs["later_first"] >= 0,
            key,
        )
        kind = next(t for t in KINDS if key.endswith("-" + t))
        counts[kind].update(obs)
        counts[kind]["rows"] += 1
    require(
        all(v["nonascending"] > 0 and v["rows"] == 22 for v in counts.values()),
        "orders",
    )
    print(len(prev), "controls", len(rows), "traces", counts)


def run(d, b, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    if not audit:
        d.mkdir()

    def stamps():
        return {
            "binary": digest(b.read_bytes()),
            "solver": digest(Path(shutil.which("NuSMV")).read_bytes()),
            "view": digest((V.parents[1] / "tools/visualizer/model.py").read_bytes()),
        }

    tools = stamps()
    controls = {k: legacy.trial(d, b, k, y, audit) for k, y, _ in legacy.cases()}
    with ThreadPoolExecutor(4) as pool:
        work = {
            k: pool.submit(public.trial, d / k, b, k, case, audit)
            for k, case in examples()
        }
        traces = {k: t.result() for k, t in work.items()}
    require(tools == stamps(), "changed")
    data = {**tools, "control": controls, "traces": traces}
    if not audit:
        dump(d / "trace.json", data)
    require(read((d / "trace.json").read_bytes()) == data, "archive")
    check(data)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        check(read(Path(__file__).with_name("trace.json").read_bytes()))
    else:
        run(
            Path(sys.argv[1]).resolve(),
            Path(sys.argv[2]).resolve(),
            "--audit" in sys.argv,
        )
