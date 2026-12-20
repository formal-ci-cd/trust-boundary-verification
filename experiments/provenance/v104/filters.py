"""Contrast before-filter and after-filter assumptions on four concrete workspaces."""

from pathlib import Path
from itertools import product
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import argparse, sys

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v103"))
from presence import (
    files,
    read,
    emit,
    require,
    digest,
    check_solver,
    build,
    verify,
    extract,
    solve,
    sha,
    NAMES,
)

CONCRETE = ["target", "other", "hidden", "empty"]


def material(kind, hidden, policy, missing):
    x = dict(
        mode="opaque" if kind == "opaque" else "write" if kind == "target" else "skip",
        other=kind == "other",
        save=True,
        receive=True,
        write=True,
        assume=policy == "before",
        missing=missing,
    )
    f, opts = files(x)
    y = f["source.yml"].decode()
    if kind == "hidden":
        y = y.replace(
            "      - if: true\n        uses:",
            "      - run: echo gray > container/.marker\n      - if: true\n        uses:",
        )
        require(".marker" in y, "hidden")
    if hidden:
        y += "          include-hidden-files: true\n"
    if policy == "after":
        opts.append("--assume-upload-present")
    f["source.yml"] = y.encode()
    return f, opts


def reference(kind, hidden, policy, missing):
    if kind == "opaque":
        table = [reference(c, hidden, policy, missing) for c in CONCRETE]
        return {k: any(r[k] for r in table) for k in table[0]}
    present = kind != "empty"
    eligible = present and (kind != "hidden" or hidden)
    attempt = dict(no=True, before=present, after=eligible)[policy]
    empty = attempt and not eligible
    return dict(
        initial=True,
        attempt=attempt,
        empty_attempt=empty,
        failed=empty and missing == "error",
        done=attempt and (eligible or missing == "warn"),
        saved_any=eligible,
        saved_other=eligible and kind != "target",
        saved_target=kind == "target",
        placed=kind == "target",
        scoped=kind == "target",
    )


def design():
    for i, args in enumerate(
        product(
            CONCRETE + ["opaque"],
            [False, True],
            ["no", "before", "after"],
            ["warn", "error"],
        )
    ):
        files_, opts = material(*args)
        yield (
            f"f{i:02d}",
            dict(
                args=list(args),
                files={n: sha(v) for n, v in files_.items()},
                opts=opts,
                expected=reference(*args),
            ),
        )


def one(b, d, r, audit):
    data, opts = material(*r["args"])
    require(
        r["files"] == {k: sha(v) for k, v in data.items()} and r["opts"] == opts,
        "input",
    )
    m = build(b, d, data, audit, opts)
    if not isinstance(m, dict):
        return dict(status=m)
    [a] = m["upload_presence"]
    require(a["assumed"] == (r["args"][2] != "no"), "assumed")
    q = dict(
        initial="TRUE",
        attempt=a["attempted"],
        empty_attempt=f"({a['attempted']} & !object_0)",
        failed="pc_j0 = failed",
        done="pc_j0 = done",
        saved_any="object_0",
        saved_other="(object_0 & !pr_member_available)",
        saved_target=NAMES[1],
        placed=NAMES[2],
        scoped=NAMES[3],
    )
    smv = d / "pair.smv"
    methods = {n: solve(d / n, smv, q, n, 120, audit) for n in ["sat", "backward"]}
    ctl = verify(b, smv, d / "ctl", "ctl", 120, audit)
    ans = methods["sat"]["answer"]
    stages = (
        extract(read(d / "ctl/answer.json"))
        if ctl["answer"] != "unknown"
        else ["unknown"] * 4
    )
    require(
        ans == methods["backward"]["answer"]
        and stages == ["reach", ans["saved_target"], ans["placed"], ans["scoped"]],
        "agreement",
    )
    diff = [
        k
        for k, v in r["expected"].items()
        if ans[k] != ("reach" if v else "unreachable")
    ]
    return dict(
        status="done",
        methods=methods,
        ctl=ctl,
        model=digest(smv),
        mapping=digest(d / "pair.smv.map.json"),
        diff=diff,
    )


def run(a):
    b = a.binary.resolve()
    require(
        digest(b) == "22dbb4d2d5f832b81ec4bcd9296950e2b06e18c13a0a8d47903a309022e96962",
        "binary",
    )
    check_solver()
    d = a.root
    plan = dict(design())
    if a.freeze:
        d.mkdir()
        emit(d / "plan.json", plan)
        print(digest(d / "plan.json"))
        return
    require(digest(d / "plan.json") == a.pin and read(d / "plan.json") == plan, "plan")
    out = d / "grid"
    if not a.audit:
        out.mkdir()
    with ThreadPoolExecutor(10) as pool:
        results = dict(
            zip(
                plan,
                pool.map(lambda k: one(b, out / k, plan[k], a.audit), plan),
                strict=True,
            )
        )
    emit(out / "rows.json", results)
    print(
        len(results),
        Counter(v["status"] for v in results.values()),
        Counter(t for v in results.values() for t in v.get("diff", [])),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("binary", "root"):
        p.add_argument(k, type=Path)
    for k in ("audit", "freeze"):
        p.add_argument("--" + k, action="store_true")
    p.add_argument("--pin")
    run(p.parse_args())
