"""Paired unreduced CTL checks, changing only the artifact selection assumption."""

from pathlib import Path
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import argparse, resource, threading, time, sys

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v138"), str(V / "v137")]
from controls138 import (
    questions,
    material,
    PLAN,
    inspect_log,
    NAMES,
    read,
    require,
    emit,
    digest,
    check_solver,
    atom,
)
from reader137 import BUILD, build


def profile(m, evidence, data):
    query = questions(evidence, data)
    old = query["old"]
    ok = f"outcome_j1_s1 = {atom('success')}"
    fail = f"outcome_j1_s1 = {atom('failure')}"
    valid = "(!cancelled_j0 & !cancelled_j1)"
    query.update(
        old_unselected=f"({old} & {valid} & object_0 & {fail})",
        old_without_store=f"({old} & !object_0 & pc_j0 = cancelled)",
        old_cancel_reader=f"({old} & cancelled_j1)",
        old_success_with_store=f"({old} & {valid} & object_0 & {ok})",
        old_failed=f"({old} & {fail})",
        normal_attempt=f"(pc_j1 = s2 & {valid} & object_0 & {ok})",
        normal_failed=f"(pc_j1 = s2 & {valid} & object_0 & {fail})",
        normal_unstored=f"(pc_j1 = s2 & {valid} & !object_0)",
        no_attempt=f"(pc_j1 = s2 & {valid} & object_0 & !({ok}) & !({fail}))",
    )
    body = m.read_text().split("\nCTLSPEC ")[0]
    require("aux135_" not in body and "CTLSPEC" not in body, "body")
    body += "\nDEFINE\n" + "".join(f"  aux135_{n} := {q};\n" for n, q in query.items())
    body += (
        "".join("CTLSPEC AG !aux135_" + n + ";\n" for n in query) + "INVARSPEC FALSE;\n"
    )
    return body, query


def main(a):
    check_solver()
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    threading.stack_size(4 << 20)
    b = a.binary.resolve()
    require(digest(b) == BUILD, "compiler")
    s = a.archive / "stage137"
    previous = a.archive / "stage138"
    pins = read(V / "v138/summary.json")["hashes"]
    require(
        digest(s / "plan.json") == PLAN
        and digest(previous / "rows.json") == pins["fresh"]
        and digest(s / "all/rows.json") == pins["old"],
        "reference",
    )
    inputs = {k: (f, r) for k, f, r in material()}
    require({k: r for k, (f, r) in inputs.items()} == read(s / "plan.json"), "inputs")
    original = read(s / "all/rows.json")
    results = read(previous / "rows.json")

    def one(k):
        d = a.out / k
        f, r = inputs[k]
        y = build(b, d, f, a.audit, r["opts"] + ["--require-artifact-selection"])
        require(isinstance(y, dict) and y["require_artifact_selection"], "variant")
        record = {}
        for arm, root in [("default", s / "all" / k), ("required", d)]:
            m = root / "pair.smv"
            mapping = m.with_suffix(".smv.map.json")
            if arm == "default":
                require(
                    digest(m) == original[k]["model"]
                    and digest(mapping) == original[k]["mapping"],
                    "base",
                )
            body, q = profile(m, read(mapping), r)
            folder = d / arm
            if not a.audit:
                folder.mkdir()
            row = inspect_log(folder, body, list(q), a.audit)
            require(
                row["status"] == "ok" and row["answers"]["initial"] == "reach",
                f"{k} {arm} {row['status']}",
            )
            if arm == "default":
                require(
                    all(
                        row["answers"][n] == t for n, t in results[k]["answers"].items()
                    ),
                    "retest",
                )
            record[arm] = dict(**row, original=digest(m))
        return record

    rows = {}
    with ThreadPoolExecutor(10) as pool:
        tasks = {pool.submit(one, k): k for k in inputs}
        for i, t in enumerate(as_completed(tasks), 1):
            rows[tasks[t]] = t.result()
            if i % 96 == 0:
                print(time.strftime("%X"), i, flush=True)
    emit(a.out / "rows.json", rows)
    groups = {}
    for k, t in rows.items():
        x = inputs[k][1]["design"]
        selected = x["old"] and x["created"] and x["download"]
        for name in ["all", "panel" if selected else "controls"]:
            group = groups.setdefault(
                name,
                dict(n=0, default=Counter(), required=Counter(), changes=Counter()),
            )
            group["n"] += 1
            for arm in ["default", "required"]:
                for q, v in t[arm]["answers"].items():
                    group[arm][q] += v == "reach"
                    if arm == "required":
                        group["changes"][q] += t["default"]["answers"][q] != v
    emit(a.out / "summary.json", dict(groups=groups, rows=digest(a.out / "rows.json")))
    print("panel", groups["panel"])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("binary", "archive", "out"):
        p.add_argument(k, type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
