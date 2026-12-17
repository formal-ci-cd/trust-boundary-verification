"""Search with a restricted schedule, then validate the exact path in the full SMV."""

import argparse
import re
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from layout_terms import questions
from paired import get
from scan import digest, require, write

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v9"))
import replay
import witnesses
from cohorts import consistency


def run(d, cmd, timeout):
    (d / "commands").write_bytes(cmd)
    try:
        with (d / "run.log").open("xb") as log:
            r = subprocess.run(
                ["NuSMV", "-int"],
                check=False,
                input=cmd,
                stdout=log,
                stderr=subprocess.STDOUT,
                cwd=d,
                timeout=timeout,
            )
    except subprocess.TimeoutExpired:
        return None, b""
    return r.returncode, (d / "run.log").read_bytes()


def one(args, case):
    mode, key = case["mode"], case["key"]
    d = args.output / mode / key
    d.mkdir()
    source = args.input / mode / key
    model = source / "model.smv"
    require(case["model"] == digest(model), key)
    m = get(source / "model.smv.map.json")
    kind = "object" if args.kind == "object" else "member"
    if args.kind == "typed":
        _, flags = questions(m)
    else:
        flags = sorted({r["received"] for r in m[kind + "_receipts"]})
    require(flags, "no target")
    wanted = {r["object"] for r in m[kind + "_receipts"] if r["received"] in flags}
    require(
        set(flags) == {r["received"] for r in m[kind + "_receipts"]}, "mixed targets"
    )
    m["object_receipts"] = [r for r in m["object_receipts"] if r["object"] in wanted]
    code = model.read_text()
    core = code.split("\nCTLSPEC ")[0]
    observer = "\nDEFINE\n  v3_received := (" + " | ".join(flags) + ");\n"
    # Only add constraints. A witness must also pass execute_traces on the unmodified model.
    row = {
        "mode": mode,
        "key": key,
        "model": case["model"],
        "verdict": "unknown",
        "trials": [],
    }
    pattern = re.compile(rf"(?m)^ +{kind}_receipt_\d+ = TRUE *$".encode())
    for rank in range(1 if args.direct else args.schedules):
        plan = witnesses.choose(m, code, "object", rank)
        if args.direct:
            plan = {"cost": sum(len(v) for v in witnesses.pcs(code).values())}
        if not plan:
            break
        trial = d / str(rank)
        trial.mkdir()
        k = min(300, plan["cost"])
        if args.direct:
            selected = core + observer
        elif args.reduced:
            augmented = consistency.probes(m, core)[0] + observer
            selected, _, _ = witnesses.reduce_model(augmented, plan["order"])
        else:
            selected = witnesses.specialized(core + observer, plan["order"])
        (trial / "model.smv").write_text(selected)
        rc, trace = run(trial, witnesses.commands(kind, k), args.timeout)
        step = {"k": k, "exit": rc, "trace": digest(trial / "run.log")}
        row["trials"].append(step)
        if rc != 0 or b"COMPLETE" not in trace or b" is false" not in trace:
            continue
        states = re.split(rb"-> State: 1\.\d+ <-", trace)[1:]
        matches = [i for i, state in enumerate(states) if pattern.search(state)]
        require(matches and len(states) == k + 1, "trace alignment")
        depth = matches[0]
        xml, _ = replay.prefix(code, trace, depth, kind)
        validation = trial / "verify"
        validation.mkdir()
        (validation / "model.smv").write_text(code)
        require(digest(validation / "model.smv") == row["model"], key)
        (validation / "proof.xml").write_bytes(xml)
        status, log = run(validation, replay.commands("proof.xml"), args.timeout)
        step.update(
            verify=replay.answer(log, status, depth) if status == 0 else "unknown",
            proof=digest(validation / "proof.xml"),
            log=digest(validation / "run.log"),
        )
        if step["verify"] == "replayed":
            row.update(verdict="reach", steps=depth)
            break
    write(d / "row.json", row)
    return row


def main():
    p = argparse.ArgumentParser()
    p.add_argument("input", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--timeout", type=int, default=45)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--schedules", type=int, default=2)
    p.add_argument("--kind", default="typed", choices=["typed", "member", "object"])
    p.add_argument("--retry", type=Path)
    p.add_argument("--reduced", action="store_true")
    p.add_argument("--input-mode", action="store_true")
    p.add_argument("--direct", action="store_true")
    p.add_argument("--only", nargs="+")
    args = p.parse_args()
    labels = ["layout", "both"]
    if args.kind == "typed":
        cases = [r for r in get(args.input / "all.json") if r.get("named")]
        require(len(cases) == 56, "case set changed")
    else:
        labels = ["input"] if args.input_mode else ["watch", "strict"]
        field = "media" if args.kind == "object" else "named"
        cases = [
            {"key": r["key"], "mode": label, "model": r["model"]}
            for label in labels
            for r in get(args.input / label / "records.json")
            if r.get(field)
        ]
        require(
            len(cases) == len(labels) * (92 if field == "media" else 6),
            "case set changed",
        )
        cases.sort(
            key=lambda r: (
                (args.input / r["mode"] / r["key"] / "model.smv").stat().st_size
            )
        )
    if args.only:
        cases = [r for r in cases if r["key"] in args.only]
        require({r["key"] for r in cases} == set(args.only), "missing key")
    if args.retry:
        unresolved = {
            (r["key"], r["mode"], r["model"])
            for r in get(args.retry / "all.json")
            if r["verdict"] == "unknown"
        }
        cases = [r for r in cases if (r["key"], r["mode"], r["model"]) in unresolved]
        require(len(cases) == len(unresolved), "retry targets")
    args.output.mkdir()
    for label in labels:
        (args.output / label).mkdir()
    with ThreadPoolExecutor(args.workers) as pool:
        rows = list(pool.map(lambda r: one(args, r), cases))
    write(args.output / "all.json", rows)
    print(Counter((r["mode"], r["verdict"]) for r in rows))


if __name__ == "__main__":
    main()
