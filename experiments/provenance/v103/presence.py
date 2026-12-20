"""Input availability vs. a particular member. No shell commands are executed."""

from itertools import product
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from collections import Counter
import argparse, sys

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v101"))
from stages import (
    build,
    read,
    digest,
    emit,
    require,
    verify,
    extract,
    solve,
    sha,
    check_solver,
    NAMES,
)
from joint import fixture


def files(x):
    enabled = x["mode"] not in ["skip", "opaque_skip"]
    f = fixture(
        dict(
            medium="artifact",
            origin="fork",
            label="amber",
            enabled=True,
            create=enabled,
            save=x["save"],
            permission="write" if x["write"] else "read",
            receive=x["receive"],
            after="keep",
        )
    )
    t = f["source.yml"].decode()
    if x["mode"].startswith("opaque"):
        t = t.replace("echo amber > container/sample.txt", "make example")
    before, marker, after = t.partition("        uses: actions/upload-artifact")
    require(marker, "upload")
    pre, flag = before.rsplit("      - if:", 1)
    if x["mode"] == "delete":
        pre += "      - run: rm container/sample.txt\n"
    if x["other"]:
        pre += "      - run: echo green > container/sibling.txt\n"
    t = pre + "      - if:" + flag + marker + after
    f["source.yml"] = (t + f"          if-no-files-found: {x['missing']}\n").encode()
    opts = [
        "--trace-upload-presence",
        "--observe-member",
        "object_0:sample.txt",
        "--trace-lineage",
        "object_0:sample.txt",
        "--lineage-receipt",
        "1:0",
        "--require-artifact-selection",
        "--trace-pr-placement",
        "stages",
    ]
    if x["assume"]:
        opts += ["--assume-upload-input"]
    return f, opts


def reference(x):
    target = x["mode"] in ("write", "opaque")
    available = x["save"] and (target or x["other"])
    attempt = available or (x["save"] and not x["assume"])
    saved = x["save"] and target
    placed = saved and x["receive"]
    # Unknown regions may also contain unnamed siblings. The no-object
    # path is constrained by the presence assumption and by filtering.
    no_input = x["save"] and not x["other"] and x["mode"] != "write"
    return dict(
        initial=True,
        context=True,
        available=available,
        attempt=attempt,
        object=available,
        saved=saved,
        placed=placed,
        scoped=placed and x["write"],
        impossible=False,
        empty_attempt=no_input and not x["assume"],
    )


def design():
    for i, bits in enumerate(
        product(
            ["write", "skip", "opaque", "opaque_skip", "delete"],
            *([[False, True]] * 5),
            ["warn", "error"],
        )
    ):
        x = dict(
            zip(
                ["mode", "save", "receive", "other", "write", "assume", "missing"],
                bits,
                strict=True,
            )
        )
        f, args = files(x)
        yield (
            f"h{i:03d}",
            dict(
                x=x,
                args=args,
                files={n: sha(v) for n, v in f.items()},
                expect=reference(x),
            ),
        )


def one(b, d, r, audit):
    f, args = files(r["x"])
    require(
        args == r["args"] and {n: sha(v) for n, v in f.items()} == r["files"], "inputs"
    )
    m = build(b, d, f, audit, args)
    if not isinstance(m, dict):
        return dict(status=m)
    [a] = m["upload_presence"]
    require(
        a["assumed"] == r["x"]["assume"] and a["objects"] == ["object_0"], "presence"
    )
    q = dict(
        initial="TRUE",
        context=NAMES[0],
        available=a["available"],
        attempt=a["attempted"],
        object="object_0",
        saved=NAMES[1],
        placed=NAMES[2],
        scoped=NAMES[3],
        impossible="(pr_placement & !pr_member_available)",
        empty_attempt=f"({a['attempted']} & !object_0)",
        unselected="(object_0 & !pr_member_available)",
        empty=a["empty"],
        done="pc_j0 = done",
        failed="pc_j0 = failed",
    )
    path = d / "pair.smv"
    methods = {n: solve(d / n, path, q, n, 120, audit) for n in ["sat", "backward"]}
    ctl = verify(b, path, d / "ctl", "ctl", 120, audit)
    stages = (
        extract(read(d / "ctl/answer.json"))
        if ctl["answer"] != "unknown"
        else ["unknown"] * 4
    )
    ans = methods["backward"]["answer"]
    require(
        ans == methods["sat"]["answer"]
        and stages == [ans[k] for k in ["context", "saved", "placed", "scoped"]],
        "solver",
    )
    mismatch = [
        k for k, v in r["expect"].items() if ans[k] != ("reach" if v else "unreachable")
    ]
    return dict(
        status="done",
        diff=mismatch,
        methods=methods,
        stages=stages,
        ctl=ctl,
        model=digest(path),
        mapping=digest(path.with_suffix(".smv.map.json")),
    )


def main(a):
    b = a.binary.resolve()
    check_solver()
    require(
        digest(b) == "22dbb4d2d5f832b81ec4bcd9296950e2b06e18c13a0a8d47903a309022e96962",
        "compiler",
    )
    plan = dict(design())
    d = a.root
    if a.freeze:
        d.mkdir()
        emit(d / "plan.json", plan)
        print(digest(d / "plan.json"))
        return
    require(
        read(d / "plan.json") == plan and digest(d / "plan.json") == a.pin, "design"
    )
    out = d / ("pilot" if a.small else "grid")
    if not a.audit:
        out.mkdir()
    keys = [
        k
        for i, k in enumerate(plan)
        if not a.small or i % 64 in [48, 50, 53, 55, 61, 63]
    ]
    with ThreadPoolExecutor(12) as pool:
        rows = dict(
            zip(
                keys,
                pool.map(lambda k: one(b, out / k, plan[k], a.audit), keys),
                strict=True,
            )
        )
    emit(out / "rows.json", rows)
    print(
        len(rows),
        Counter(r["status"] for r in rows.values()),
        Counter(k for r in rows.values() for k in r.get("diff", [])),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("binary", "root"):
        p.add_argument(k, type=Path)
    for k in ("freeze", "small", "audit"):
        p.add_argument("--" + k, action="store_true")
    p.add_argument("--pin")
    main(p.parse_args())
