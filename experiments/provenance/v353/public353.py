"""Join common CTL answers, CLI classification, and source locations from real counterexamples."""

import re
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from itertools import pairwise
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / k) for k in ("v340", "v346", "v347")]
import reference340 as ordered
import reference347 as grouped
from parallel346 import SOLVER, stimuli
from scale316 import run
from trial340 import digest, dump, encode, read, require

ARCHIVED = "8b23c253d7d60b4e5a2f4bd628e21d6667c9fa4c0dd3c98a40835fe0bb41a02f"
FIRST = {
    "011101",
    "010101",
    "110101",
    "RR-01-01",
    "RHH-101-01",
    "HRHR-1001-10",
    "RRRR-0000-01",
}


def cases():
    orig = read((V / "v340/results.json").read_bytes())
    old = read((V / "v346/results.json").read_bytes())
    rows = {}
    for k, r in ordered.registry().items():
        rows[k] = (
            ordered.inputs(tuple(map(int, k))),
            r,
            orig["rows"][k]["model"],
            orig["rows"][k]["map"],
        )
    for k, r in stimuli().items():
        rows[k] = (grouped.inputs(k), r, *old["rows"][k][1:3])
    require(len(rows) == 544 and FIRST <= rows.keys(), "cases")
    return rows


def expected(want, kind):
    def term(fname):
        return want["no_boundary_outcome_" + kind + fname]

    def group(s):
        return {
            key: term(s + key) for key in ("only_yes", "only_no", "branch", "stuck")
        }

    require(term("") and not term("_stuck"), "every checkpoint can finish")
    return {
        "reachable": True,
        "anywhere": group("_"),
        "on_entry": group("_entry_"),
        "may_lose_completion": term("_may_block"),
        "may_run_forever": term("_may_diverge"),
        "yes_required_on_completion": not term("_no"),
        "no_required_on_completion": not term("_yes"),
    }


def position_counts(result, d, m, y):
    sys.path.insert(0, str(V.parents[1] / "tools" / "visualizer"))
    from model import build_view, enrich

    files = {
        n: {"name": n, "text": blob.decode()}
        for n, blob in y.items()
        if n.endswith(".yml")
    }
    origins = [
        i
        for i, l in enumerate(files["source.yml"]["text"].splitlines(), 1)
        if l.lstrip().startswith("- uses:")
    ]
    group = m["ir"]["jobs"][0]["steps"][1:]
    require(len(group) == len(origins), "counts")
    view = build_view(m, read((d / "pair.smv.transitions.json").read_bytes()), files)
    cases = enrich(result["witnesses"], view)
    counts = Counter()
    for witness in cases:
        order = []
        steps = witness["states"]
        for previous, current in pairwise(steps):
            old = previous["values"]
            now = current["values"]
            pending = "v70656e64696e67"
            progress = [
                i
                for i in range(len(group))
                if old.get(f"outcome_j0_s{i + 1}") == pending
                and now.get(f"outcome_j0_s{i + 1}")
                in ("v73756363657373", "v6661696c757265", "v736b6970706564")
            ]
            if not progress:
                continue
            [child] = progress
            require(
                previous["inputs"]["actor"] == "1"
                and int(previous["inputs"]["parallel_choice_j0_s1"]) == child,
                "selection",
            )
            path = group[child]["source"]
            require(
                previous["source_locations"] == [path],
                ("source", previous["source_locations"], path),
            )
            event = current["event"]
            require(
                event["acted"] == f"0:s{child + 1}"
                and event["location"]["logical"] == path
                and event["location"]["start"] == origins[child],
                event,
            )
            order.append(child)
            counts["actions"] += 1
        if order:
            counts["paths"] += 1
            counts["nonascending"] += order != sorted(order)
            counts["later_first"] += order[0] != 0
    return dict(counts)


def trial(d, b, key, case, audit):
    y, r, model, mapping = case
    if not audit:
        d.mkdir()
        for n, blob in y.items():
            (d / n).write_bytes(blob)
    require({n: digest((d / n).read_bytes()) for n in y} == r["inputs"], key)

    def call(cmd, tag):
        p = d / (tag + ".json")
        if not audit:
            dump(p, run(cmd, d, tag))
        actual = read(p.read_bytes())
        require(
            actual["cmd"] == cmd and actual["code"] == 0, (key, tag, actual["code"])
        )

    call(
        [
            str(b),
            "compile",
            "source.yml",
            "reader.yml",
            "--scenario",
            "settings.json",
            "--export-transitions",
            "--output",
            "pair.smv",
        ],
        "build",
    )
    raw = (d / "pair.smv").read_bytes()
    meta = (d / "pair.smv.map.json").read_bytes()
    call(
        [
            str(b),
            "compile",
            "source.yml",
            "reader.yml",
            "--scenario",
            "settings.json",
            "--output",
            "base.smv",
        ],
        "baseline",
    )
    uninstrumented = (d / "base.smv").read_bytes()
    require(
        digest(uninstrumented) == model
        and digest(meta) == mapping
        and (d / "base.smv.map.json").read_bytes() == meta,
        (key, "plain model identity"),
    )
    count = len(read(meta)["ir"]["jobs"])
    defs = re.findall(rb"^  visual_write_j([0-9]+) := [^;\n]+;\n", raw, re.MULTILINE)
    stripped = re.sub(
        rb"^  visual_write_j[0-9]+ := [^;\n]+;\n", b"", raw, flags=re.MULTILINE
    )
    require(
        sorted(map(int, defs)) == list(range(count))
        and raw.count(b"visual_write_j") == count
        and stripped == uninstrumented,
        (key, "observation only"),
    )

    call(
        [
            str(b),
            "verify",
            "pair.smv",
            "--dynamic-reordering",
            "--timeout",
            "300",
            "--log",
            "check.log",
        ],
        "report",
    )
    res = read((d / "report.log").read_bytes())
    m = read(meta)
    log = (d / "check.log").read_bytes()
    require(
        res["status"] == "completed-with-unknown-coverage"
        and res["initial_states_nonempty"]
        and res["ctl_initial_states_nonempty"]
        and b"No deadlock state exists" in log
        and [d["code"] for d in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        (key, "adoption"),
    )
    vals = {v["expression"]: v["value"] for v in res["properties"]}
    desired = r["expected"]
    common = {n: v for n, v in desired.items() if n.startswith("no_")}
    require(
        len(common) == 29
        and all(vals[m["properties"][n]] is (not v) for n, v in common.items()),
        key,
    )
    classes = {"boundary_outcome_" + t: expected(desired, t) for t in ("saved", "sent")}
    require(encode(res["completions"]) == encode(classes), "complete summary")
    hr = position_counts(res, d, m, y) if "-" in key else {}
    return [model, mapping, digest(log), digest(encode(classes)), hr]


def summary(out, group, *, ref=None):
    if ref is None:
        ref = cases()
    require(
        out["tools"][1] == SOLVER
        and len(out["tools"][0]) == 64
        and out["view"]
        == digest((V.parents[1] / "tools/visualizer/model.py").read_bytes()),
        "tools",
    )
    ids = (
        FIRST
        if group == "pilot"
        else ref.keys() - FIRST
        if group == "rest"
        else ref.keys()
    )
    require(out["rows"].keys() == ids, "inventory")
    total = Counter()
    for k, (model, mapping, log, phases, cnt) in out["rows"].items():
        _, r, *pair = ref[k]
        require(
            [model, mapping] == pair
            and len(log) == 64
            and digest(
                encode(
                    {
                        "boundary_outcome_" + t: expected(r["expected"], t)
                        for t in ("saved", "sent")
                    }
                )
            )
            == phases,
            k,
        )
        if "-" in k:
            require(
                cnt["paths"] > 0
                and cnt["actions"] >= cnt["paths"] >= cnt["nonascending"] >= 0
                and 0 <= cnt["later_first"] <= cnt["paths"],
                k,
            )
            total.update(cnt)
            total["cases"] += 1
            total["reverse_cases"] += bool(cnt["nonascending"])
        else:
            require(not cnt, k)
    print(
        group, len(ids), "matched CTL", len(ids) * 29, "traces", dict(total), flush=True
    )
    require(total["nonascending"] and total["later_first"], "only natural order")
    return total


def main(d, b, group, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    require(group in ("pilot", "rest"), "trial")

    def tools():
        return [digest(x.read_bytes()) for x in (b, Path(shutil.which("NuSMV")))]

    stamp = tools()
    require(stamp[1] == SOLVER, "solver")
    root = d / group
    if not audit:
        root.mkdir()
    if group == "rest":
        prior = read((d / "pilot/results.json").read_bytes())
        require(prior["tools"] == stamp, "same binary")
        summary(prior, "pilot")
    rows = {}
    with ThreadPoolExecutor(4) as pool:
        work = {
            pool.submit(trial, root / k, b, k, r, audit): k
            for k, r in cases().items()
            if (k in FIRST) == (group == "pilot")
        }
        for job in as_completed(work):
            rows[work[job]] = job.result()
            if len(rows) % 100 == 0:
                print(group, len(rows), flush=True)
    require(stamp == tools(), "stability")
    out = {
        "tools": stamp,
        "view": digest((V.parents[1] / "tools/visualizer/model.py").read_bytes()),
        "rows": rows,
    }
    if not audit:
        dump(root / "results.json", out)
    require(read((root / "results.json").read_bytes()) == out, "rows")
    summary(out, group)
    if group == "rest":
        rows.update(prior["rows"])
        summary(out, "combined")
        if not audit:
            dump(d / "results.json", out)
        require(read((d / "results.json").read_bytes()) == out, "combined")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        data = read(Path(__file__).with_name("results.json").read_bytes())
        require(data["tools"] == [ARCHIVED, SOLVER], "registered build")
        total = summary(data, "combined")
        require(
            total
            == {
                "actions": 23727,
                "paths": 8759,
                "nonascending": 5141,
                "later_first": 5483,
                "cases": 480,
                "reverse_cases": 460,
            },
            "saved counts",
        )
    else:
        main(
            Path(sys.argv[1]).resolve(),
            Path(sys.argv[2]).resolve(),
            sys.argv[3],
            "--audit" in sys.argv,
        )
