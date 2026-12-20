"""Synthetic, same-name saved revisions and a single immutable consumer."""

import sys, argparse, time
from pathlib import Path
from collections import Counter
from itertools import product
from concurrent.futures import ThreadPoolExecutor, as_completed

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v92"))
from joint import (
    build,
    read,
    emit,
    digest,
    require,
    check_solver,
    fixture,
    safety,
    sha,
    SYMBOLS,
    ctl_values,
)
from experiment import solve
from trace79 import atom


def data(x):
    f = fixture(
        dict(
            medium="artifact",
            origin="fork",
            label="amber",
            create=True,
            save=x["first"],
            enabled=True,
            receive=True,
            permission="write" if x["write"] else "read",
            after="delete",
        )
    )
    f["source.yml"] += (
        f"""      - run: echo {"amber" if x["equal"] else "blue"} > container/sample.txt
      - if: {str(x["second"]).lower()}
        continue-on-error: {str(x["keep"]).lower()}
        uses: actions/upload-artifact@v4
        with:
          name: example
          path: container/
          overwrite: {str(x["overwrite"]).lower()}
"""
    ).encode()
    if x["gate"] != "all":
        f["reader.yml"] = f["reader.yml"].replace(
            b"  reader:\n",
            f"  reader:\n    if: github.event.workflow_run.conclusion == '{x['gate']}'\n".encode(),
        )
    return f


def expected(x):
    possibilities = []
    for deleted in [False, True] if x["overwrite"] else [False]:
        current = "old" if x["first"] else None
        failed = False
        if x["second"]:
            if current and not deleted:
                failed = True
            else:
                current = "new"
        conclusion = "failure" if failed and not x["keep"] else "success"
        got = current if x["gate"] in ("all", conclusion) else None
        possibilities.append(
            dict(
                initial=True,
                old=got == "old",
                new=got == "new",
                stored_old=current == "old",
                stored_new=current == "new",
                both=False,
                after_removed=False,
                wrong_origin=False,
                conflict=failed,
                overwritten=x["first"] and current == "new",
                old_after_error=failed and got == "old",
                pr=got is not None,
                scoped=got is not None and x["write"],
            )
        )
    return {k: any(x[k] for x in possibilities) for k in possibilities[0]}


def design():
    for i, bits in enumerate(
        product(*([[False, True]] * 6), ["all", "success", "failure"])
    ):
        x = dict(
            zip(
                ["first", "second", "overwrite", "keep", "equal", "write", "gate"],
                bits,
                strict=True,
            )
        )
        yield (
            f"g{i:03d}",
            dict(
                x=x, files={k: sha(v) for k, v in data(x).items()}, expected=expected(x)
            ),
        )


def queries(m):
    a, b = sorted(m["run_pair"]["placements"], key=lambda x: x["receipt"]["object"])
    require(
        [o["step"] for o in m["objects"]] == [1, 3]
        and [p["receipt"]["object"] for p in (a, b)] == ["object_0", "object_1"]
        and a["file"] == b["file"],
        "slots",
    )
    old, new = a["pr_placed"], b["pr_placed"]
    ok = "(pc_j0 = done | pc_j0 = failed)"
    fail = "outcome_j0_s3 = " + atom("failure")
    return dict(
        initial="TRUE",
        old=f"({ok} & {old})",
        new=f"({ok} & {new})",
        stored_old=f"({ok} & object_0)",
        stored_new=f"({ok} & object_1)",
        both=f"({old} & {new})",
        after_removed=f"({old} & !object_0)",
        wrong_origin="(run_pair_placement xor pr_placement)",
        conflict=f"({ok} & {fail})",
        overwritten=f"({ok} & object_1 & outcome_j0_s1 = {atom('success')})",
        old_after_error=f"({ok} & {fail} & {old})",
        pr=f"({ok} & pr_placement)",
        scoped=f"({ok} & pr_placement_contents_write)",
        free_old=old,
        free_new=new,
        free="pr_placement",
        free_write="pr_placement_contents_write",
    )


def test(b, d, r, audit):
    files = data(r["x"])
    opts = ["--require-artifact-selection", "--trace-pr-placement", "any"]
    require({k: sha(v) for k, v in files.items()} == r["files"], "files")
    m = build(b, d / "all", files, audit, opts)
    require(isinstance(m, dict), "compile")
    q = queries(m)
    smv = d / "all/pair.smv"
    methods = {k: solve(d / k, smv, q, k, 180, audit) for k in ("sat", "backward")}
    full = ctl_values(b, smv, d / "ctl", audit)
    answers = methods["backward"]["answer"]
    extra = {}
    for j, label in enumerate(["free_old", "free_new"]):
        out = d / label
        meta = build(
            b,
            out,
            files,
            audit,
            [
                *opts,
                "--trace-lineage",
                f"object_{j}:sample.txt",
                "--lineage-receipt",
                "1:0",
            ],
        )
        require(
            isinstance(meta, dict)
            and meta["run_pair"]["placements"] == m["run_pair"]["placements"],
            "identity",
        )
        extra[label] = safety(
            b, out / "pair.smv", out / "bdd", "bdd", SYMBOLS["any"], 120, audit
        )
    mismatches = [
        k
        for k, v in r["expected"].items()
        if answers[k] != ("reach" if v else "unreachable")
    ]
    return dict(
        solvers=methods,
        full=full,
        targets=extra,
        differences=mismatches,
        model=digest(smv),
        mapping=digest(d / "all/pair.smv.map.json"),
    )


def main(a):
    check_solver()
    b = a.binary.resolve()
    require(
        digest(b) == "7fab76c98c0ad96a4b7bd6cc794c2f7cbf25623373cd473cd46c3538ac6d5e5c",
        "binary",
    )
    plan = dict(design())
    d = a.root
    if a.freeze:
        d.mkdir()
        emit(d / "plan.json", plan)
        print(digest(d / "plan.json"))
        return
    require(
        digest(d / "plan.json") == a.pin and read(d / "plan.json") == plan, "design"
    )
    dest = d / ("pilot" if a.small else "grid")
    if not a.audit:
        dest.mkdir()
    keys = [
        k
        for i, k in enumerate(plan)
        if not a.small or i in (0, 65, 100, 144, 151, 169, 172, 176, 181, 191)
    ]
    rows = {}
    with ThreadPoolExecutor(12) as pool:
        jobs = {pool.submit(test, b, dest / k, plan[k], a.audit): k for k in keys}
        for i, f in enumerate(as_completed(jobs), 1):
            rows[jobs[f]] = f.result()
            if i % 16 == 0:
                print(time.strftime("%X"), i, flush=True)
    emit(dest / "rows.json", rows)
    print(len(rows), Counter(k for r in rows.values() for k in r["differences"]))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("binary", "root"):
        p.add_argument(k, type=Path)
    for k in ("freeze", "small", "audit"):
        p.add_argument("--" + k, action="store_true")
    p.add_argument("--pin")
    main(p.parse_args())
