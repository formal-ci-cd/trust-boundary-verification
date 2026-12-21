"""Falsify the cancellation explanation with conjunctive predicates, without reducing variables."""

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
import argparse, resource, threading, time, sys

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v135"), str(V / "v137")]
from proof135 import inspect_log, check_solver, require, digest, read, emit, NAMES
from reader137 import material, atom

PLAN = "825435d4bdca1c7a861c126355cc05c7dc6b8abcebaf156b846cd02e1a58f9ca"


def questions(m, x):
    p = m["run_pair"]
    [entry] = [
        i for i in p["placements"] if p.get("selected", i["placed"]) == i["placed"]
    ]
    file = entry["file"]
    hit = entry["placed"]
    old = f"(pc_j1 = s2 & {file} & !{hit})"
    prior = f"(pc_j1 = s1 & {file} & !{file}_shared)"
    ok = f"outcome_j1_s1 = {atom('success')}"
    q = dict(
        initial="TRUE",
        old=old,
        old_cancelled=f"({old} & pc_j0 = cancelled)",
        old_stored=f"({old} & object_0)",
        old_normal=f"({old} & !cancelled_j0 & !cancelled_j1)",
        old_success=f"({old} & {ok})",
        old_and_shared=f"({old} & {file}_shared)",
        old_and_pr=f"({old} & pr_placement)",
        prior=prior,
        received=f"(pc_j1 = s2 & {file} & {file}_shared & {hit})",
        received_unstored=f"({hit} & !object_0)",
        without_file=f"(pc_j1 = s2 & {hit} & !{file})",
        historical=f"(pc_j1 = done & {hit} & !{file}_shared)",
        final_missing=f"(pc_j1 = done & {hit} & !{file})",
        retained=f"(pc_j1 = done & {hit} & {file}_shared)",
    )
    q.update({n: n for n in NAMES})
    return q


def run(a):
    check_solver()
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    threading.stack_size(4 << 20)
    s = a.source
    require(digest(s / "plan.json") == PLAN, "plan")
    data = read(s / "plan.json")
    source = read(s / "all/rows.json")
    require(
        source.keys() == data.keys() and {k: r for k, f, r in material()} == data,
        "cohort",
    )

    def task(k):
        target = s / "all" / k
        d = a.root / k
        if not a.audit:
            d.mkdir()
        smv = target / "pair.smv"
        m = target / "pair.smv.map.json"
        require(
            digest(smv) == source[k]["model"] and digest(m) == source[k]["mapping"],
            "archive",
        )
        q = questions(read(m), data[k])
        body = smv.read_text().split("\nCTLSPEC ")[0]
        require("aux135_" not in body and "CTLSPEC" not in body, "model")
        body += "\nDEFINE\n" + "".join(
            "  aux135_" + n + " := " + t + ";\n" for n, t in q.items()
        )
        body += (
            "".join("CTLSPEC AG !aux135_" + n + ";\n" for n in q) + "INVARSPEC FALSE;\n"
        )
        return inspect_log(d, body, list(q), a.audit)

    rows = {}
    with ThreadPoolExecutor(9) as pool:
        jobs = {pool.submit(task, k): k for k in data}
        for i, t in enumerate(as_completed(jobs), 1):
            rows[jobs[t]] = t.result()
            if i % 96 == 0:
                print(i, Counter(v["status"] for v in rows.values()), flush=True)
    emit(a.root / "rows.json", rows)
    groups = {"old_target": Counter(), "others": Counter()}
    untouched = Counter()
    for k, r in rows.items():
        x = data[k]["design"]
        group = groups[
            "old_target" if x["old"] and x["created"] and x["download"] else "others"
        ]
        group["n"] += 1
        group[r["status"]] += 1
        if r["status"] != "ok":
            continue
        for q, v in r["answers"].items():
            group[q] += v == "reach"
        expected = data[k]["expected"]
        group["initial_differences"] += source[k]["status"] == "difference"
        group["old_differences"] += (r["answers"]["old"] == "reach") != expected[
            "old_only"
        ]
        group["no_cancel_differences"] += (
            r["answers"]["old_normal"] == "reach"
        ) != expected["old_only"]
        original = source[k]["methods"]
        for q, raw in [
            ("old", "old_only"),
            ("prior", "prior"),
            ("historical", "lost"),
            ("received", "receipt"),
        ]:
            require(
                original["backward"]["answer"][raw]
                == original["sat"]["answer"][raw]
                == r["answers"][q],
                k + q,
            )
        require(source[k]["ctl"] == [r["answers"][q] for q in NAMES], k)
        for key in ["status", "difference"]:
            untouched[str((key, source[k][key]))] += 1
    emit(
        a.root / "summary.json",
        dict(
            hashes=dict(
                old=digest(s / "all/rows.json"), fresh=digest(a.root / "rows.json")
            ),
            groups=groups,
            initial=untouched,
        ),
    )
    print(groups)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for n in ("source", "root"):
        p.add_argument(n, type=Path)
    p.add_argument("--audit", action="store_true")
    run(p.parse_args())
