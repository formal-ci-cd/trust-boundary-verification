"""Matched synthetic materialisation and non-materialisation controls."""

from pathlib import Path
from itertools import product
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import sys, argparse

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v79"))
from design import sha, canonical, fixture
from experiment import read, digest, emit, require, check_solver, solve, build


def files(x, mode):
    data = fixture(dict(x, enabled=True, label="amber", after="keep"))
    y = data["source.yml"].decode()
    if mode == "absent":
        y = y.replace(
            "- if: true\n        run: echo amber",
            "- if: false\n        run: echo amber",
        )
    if mode == "opaque":
        y = y.replace("echo amber > container/sample.txt", "make example")
    y = y.replace(
        "\n      - if: " + str(x["save"]).lower() + "\n        uses:",
        "\n      - run: echo green > container/sibling.txt\n      - if: "
        + str(x["save"]).lower()
        + "\n        uses:",
    )
    require(y.count("sibling.txt") == 1, "control")
    data["source.yml"] = y.encode()
    if x["tail"]:
        name = "inbox" if x["medium"] == "artifact" else "container"
        data["reader.yml"] += (
            f"      - if: false\n        run: cat {name}/sample.txt\n".encode()
        )
    return data


def reference(x, mode):
    available = (
        x["save"]
        and x["receive"]
        and (x["medium"] == "artifact" or x["origin"] == "main")
    )
    eligible = x["create"] and mode != "absent"
    optional = not x["create"] or mode != "present"
    return dict(
        initial=True,
        saved=x["save"],
        sibling=available,
        target=available and eligible,
        sibling_only=available and optional,
        both=available and eligible,
        detached=False,
        target_fork=available and eligible and x["origin"] == "fork",
        target_writable=available
        and eligible
        and x["origin"] == "fork"
        and x["permission"] == "write",
    )


def design():
    yes = (True, False)
    dims = dict(
        medium=["artifact", "cache"],
        origin=["fork", "main"],
        create=yes,
        save=yes,
        receive=yes,
        tail=yes,
        assume=yes,
        permission=["read", "write"],
    )
    for i, values in enumerate(product(*dims.values())):
        x = dict(zip(dims, values, strict=True))
        for mode in ["present", "absent", "opaque"]:
            yield (
                f"x{i:03d}-{mode}",
                dict(
                    x=x,
                    mode=mode,
                    expected=reference(x, mode),
                    files={k: sha(v) for k, v in files(x, mode).items()},
                ),
            )


def trial(a, r, d):
    data = files(r["x"], r["mode"])
    require(r["files"] == {n: sha(b) for n, b in data.items()}, "input")
    extra = [
        "--observe-member",
        "object_0:sample.txt",
        "--require-artifact-selection",
        "--trace-lineage",
        "object_0:sample.txt",
        "--lineage-receipt",
        "1:0",
    ]
    if r["x"]["assume"]:
        extra += ["--assume-upload-input"]
    m = build(a.binary.resolve(), d, data, a.audit, extra)
    if isinstance(m, str):
        return dict(status=m)
    p = m["run_pair"]
    slots = {v["receipt"]["relative_path"]: v for v in p["placements"]}
    target = slots["sample.txt"]["placed"]
    sib = slots["sibling.txt"]["placed"]
    require(
        p["selected"] == target
        and m["primary_property"] == "no_run_pair_selected"
        and m["properties"]["no_run_pair_selected"] == "AG !" + target,
        "target",
    )
    [rec] = [
        v
        for v in m["member_receipts"]
        if v["received"] == slots["sample.txt"]["member_receipt"]
    ]
    q = dict(
        initial="TRUE",
        saved="object_0",
        sibling=sib,
        target=target,
        sibling_only=f"({sib} & !{target} & pc_j1 = done)",
        both=f"({target} & {sib})",
        detached=f"({target} & !{rec['received']})",
        target_fork=f"({target} & fork_r0 & {rec['untrusted']})",
        target_writable=f"({target} & fork_r0 & {rec['scoped_write']['contents']})",
    )
    expected = r["expected"]
    require(q.keys() == expected.keys(), "terms")
    methods = {
        kind: solve(d / kind, d / "pair.smv", q, kind, 120, a.audit)
        for kind in ["sat", "backward"]
    }
    answers = methods["sat"]["answer"]
    require(answers == methods["backward"]["answer"], "agreement")
    diff = [
        k
        for k, v in expected.items()
        if answers[k] != ("reach" if v else "unreachable")
    ]
    return dict(
        status="tested",
        answers=answers,
        diff=diff,
        methods=methods,
        model=digest(d / "pair.smv"),
        mapping=digest(d / "pair.smv.map.json"),
    )


def main(a):
    check_solver()
    require(digest(a.binary) == read(V / "v85/summary.json")["binary"], "binary")
    design0 = dict(design())
    if a.freeze:
        emit(a.root / "plan.json", design0)
        print(len(design0), digest(a.root / "plan.json"))
        return
    require(
        digest(a.root / "plan.json") == a.pin and read(a.root / "plan.json") == design0,
        "pin",
    )
    dest = a.root / ("pilot" if a.small else "grid")
    if not a.audit:
        dest.mkdir()
    keys = [
        k for k in design0 if not a.small or int(k[1:4]) % 64 in (0, 6, 8, 16, 32, 38)
    ]
    with ThreadPoolExecutor(12) as pool:
        rows = dict(
            zip(
                keys,
                pool.map(lambda k: trial(a, design0[k], dest / k), keys),
                strict=True,
            )
        )
    emit(dest / "rows.json", rows)
    print(
        len(rows),
        Counter(r["status"] for r in rows.values()),
        Counter(q for r in rows.values() for q in r.get("diff", [])),
    )
    print([(k, v["diff"]) for k, v in rows.items() if v.get("diff")][:5])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("root", type=Path)
    p.add_argument("--pin")
    for name in ["freeze", "small", "audit"]:
        p.add_argument("--" + name, action="store_true")
    main(p.parse_args())
