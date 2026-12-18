"""A read, step success and normal job termination are different observations."""

import argparse
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

for version in ("v18", "v30"):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / version))
from design import CASES, material, put, sha

# v18 also loads v6, which contains a different module named design.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v30"))
import assess
import named
import recipes
from check import unpack
from cohort import read, require

MODES = [
    "base",
    "before",
    "after",
    "same-before",
    "same-after",
    "always",
    "continue-before",
    "continue-after",
    "continue-same",
]
PIN = "67897c0f6d9f1aa74466eeb1787fa84be12d7a2cc399477fe18871b823c23009"


def predict(model, flow, dirty, right, off):
    # Reference for a two-command alphabet, separate raw step result from job status.
    inside = model in ("same-before", "same-after", "continue-same")
    skipped = model == "before"
    continued = model.startswith("continue-")
    fail = model != "base"
    attempted = not skipped
    reads = attempted and model != "same-before"
    finished = not fail or continued
    succeeded = attempted and not inside
    authorized = dirty and right
    attainable = reads and (flow == "direct" or not off)
    use = authorized and attainable
    vals = {
        "initial": True,
        "seed": True,
        "save": True,
        "receipt": True,
        "l1": authorized,
        "step_executed": attempted,
        "step_success": succeeded,
        "step_failure": attempted and inside,
        "done": finished,
        "failed": not finished,
        "origin_read": dirty and attainable,
        "l2": use,
        "l2_success": use and succeeded,
        "l2_done": use and finished,
        "l2_failed": use and not finished,
        "l2_in_failed_step": use and inside,
    }
    return {k: "reach" if v else "unreachable" for k, v in vals.items()}


def design(root):
    root.mkdir()
    plan = {}
    for medium, flow, dirty, right, kind in product(
        ["artifact", "cache"],
        ["direct", "derived"],
        [False, True],
        [False, True],
        MODES,
    ):
        key = f"{medium}-{flow}-{int(dirty)}{int(right)}-{kind}"
        folder = root / key
        material(folder, medium, CASES[flow], dirty, right)
        y = folder / "input.yml"
        lines = y.read_text().splitlines()
        final = lines.pop()
        require(final.startswith("      - run: cat "), "terminal")
        reader = final.split("run: ", 1)[1]
        cmd = "cat absent.txt"
        bad = "      - run: " + cmd
        allow = "        continue-on-error: true"
        step = 1 + int(flow == "derived")
        if kind in ("before", "always", "continue-before"):
            lines += [bad]
            step += 1
            if kind == "continue-before":
                lines.append(allow)
        if kind in ("same-before", "same-after", "continue-same"):
            ops = [cmd, reader] if kind == "same-before" else [reader, cmd]
            lines += ["      - run: |", *["          " + x for x in ops]]
            if kind == "continue-same":
                lines.append(allow)
        else:
            lines.append(final)
            if kind == "always":
                lines.append("        if: always()")
        if kind in ("after", "continue-after"):
            lines.append(bad)
            if kind == "continue-after":
                lines.append(allow)
        y.write_text("\n".join(lines) + "\n")
        plan[key] = {
            "medium": medium,
            "flow": flow,
            "case": kind,
            "dirty": dirty,
            "right": right,
            "step": step,
            "sha": {p.name: sha(p) for p in folder.iterdir()},
            "oracle": {
                m: predict(kind, flow, dirty, right, m == "off")
                for m in ["free", "off"]
            },
        }
    put(root / "design.json", plan)
    print(len(plan), sha(root / "design.json"))


def spec(m, c, mode):
    # Re-use only the phase predicates. The new observer identifies a single read in a step.
    filtered = {**m, "received_reads": {**m["received_reads"], "explicit": []}}
    sites = {s["symbol"]: s for s in m["use_sites"]}
    suffix = "/workspace/" + (
        "store/item.txt" if c["flow"] == "direct" else "result.txt"
    )
    [site] = [
        s
        for s in m["received_reads"]["explicit"]
        if sites[s["site"]]["job"] == 1 and sites[s["site"]]["file"] == suffix
    ]
    point = sites[site["site"]]
    require(point["step"] == c["step"], "read index")
    filtered["received_reads"]["explicit"] = [site]
    phase, trans = unpack(filtered, {"flow": "per-output", "off": mode == "off"})
    act = (
        "("
        + site["member_privileged_untrusted_read"]
        + " & "
        + point["scoped_write"]["contents"]
        + ")"
    )
    l2 = f"({phase['l1']} & {act})"
    status = f"outcome_j1_s{c['step']}"
    success = f"({status} = v73756363657373)"
    fail = f"({status} = v6661696c757265)"
    end = "(pc_j1 = done)"
    failed = "(pc_j1 = failed)"
    queries = {k: phase[k] for k in ("initial", "seed", "save", "receipt", "l1")}
    queries.update(
        step_executed=f"({success} | {fail})",
        step_success=success,
        step_failure=fail,
        done=end,
        failed=failed,
        origin_read=site["member_read"],
        l2=l2,
        l2_success=f"({l2} & {success})",
        l2_done=f"({l2} & {end})",
        l2_failed=f"({l2} & {failed})",
        l2_in_failed_step=f"({l2} & {fail})",
    )
    return queries, trans


def one(a, task):
    key, c, mode = task
    src = a.design / key
    d = a.output / key / mode
    require(c["sha"] == {p.name: sha(p) for p in src.iterdir()}, "drift")
    if not a.audit:
        d.mkdir(parents=True)
        cmd = [
            a.binary.resolve(),
            "compile",
            "./input.yml",
            "--scenario",
            "scenario.json",
            "--opaque-flow",
            "per-output",
            "--output",
            (d / "base.smv").resolve(),
        ]
        if mode == "off":
            cmd.append("--no-opaque-reads")
        with (d / "compile.log").open("xb") as f:
            subprocess.run(cmd, cwd=src, stdout=f, stderr=f, check=True)
    m = read(d / "base.smv.map.json")
    q, trans = spec(m, c, mode)
    require(q.keys() == c["oracle"][mode].keys(), "probes")
    model = d / "model.smv"
    text = (d / "base.smv").read_text().split("\nCTLSPEC ")[0] + "\n" + trans + "\n"
    if not a.audit:
        model.write_text(text)
    require(model.read_text() == text, "settings")
    result = {"model": sha(model), "mapping": sha(d / "base.smv.map.json")}
    for method in ["sat", "backward"]:
        path = d / method
        if not a.audit:
            path.mkdir()
            put(path / "row.json", named.check(path, model, q, method, 24, 140, True))
        recipes.parse(
            (path / "commands").read_text(),
            q.keys(),
            24 if method == "sat" else 0,
            True,
        )
        result[method] = assess.verify_direct(path, model, q, True)
    if not a.audit:
        put(d / "record.json", result)
    require(read(d / "record.json") == result, "row")
    print(key, mode, flush=True)
    return result


def run(a):
    require(sha(a.design / "design.json") == PIN, "plan")
    p = read(a.design / "design.json")
    work = [(k, c, v) for k, c in p.items() for v in ["free", "off"]]
    if not a.audit:
        a.output.mkdir()
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = {
            k + "/" + v: r
            for (k, c, v), r in zip(
                work, pool.map(lambda t: one(a, t), work), strict=True
            )
        }
    if not a.audit:
        put(a.output / "all.json", outcomes)
    require(read(a.output / "all.json") == outcomes, "report")
    print("verified", len(outcomes))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("design", type=Path)
    p.add_argument("--binary", type=Path)
    p.add_argument("--output", type=Path)
    p.add_argument("--audit", action="store_true")
    opt = p.parse_args()
    if opt.binary:
        run(opt)
    else:
        design(opt.design)
