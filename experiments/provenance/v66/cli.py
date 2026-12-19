"""Check actual verifier front-ends against direct finite reachability and deadlock tests."""

import argparse
import subprocess
from collections import Counter
from pathlib import Path
from itertools import product
from concurrent.futures import ThreadPoolExecutor
from small import require, read, write, sha, spec, reference


def total_relation(par):
    # Check every invariant state, including ones that are not reachable.
    _, _, gate, inv = par
    for i, z in product(range(3), (0, 1)):
        if inv and z:
            continue
        if not any(
            (not inv or z == 1)
            and (True, not z, z, False, take, not take, z == take, i == 0)[gate]
            for take in (False, True)
        ):
            return False
    return True


def trial(a, args):
    k, mode = args
    p = tuple(map(int, k))
    want, dead = reference(*p)
    kind = (
        "empty"
        if want == "empty"
        else "dead"
        if dead
        else "total"
        if total_relation(p)
        else "partial-unreached"
    )
    base = spec(*p).split("DEFINE\n  tbv_initial_probe")[0]
    folder = a.out / k / mode
    flags = {
        "original": [],
        "dynamic": ["--dynamic-reordering"],
        "sat": ["--safety-only", "sat"],
        "bdd": ["--safety-only", "bdd"],
    }[mode]
    params = {
        "properties": {"task": "AG !bad"},
        "primary_property": "task",
        "ir": {"diagnostics": []},
    }
    if not a.audit:
        folder.mkdir(parents=True)
        (folder / "input.smv").write_text(base)
        write(folder / "input.smv.map.json", params)
        with (folder / "answer").open("xb") as out, (folder / "err").open("xb") as err:
            proc = subprocess.run(
                [
                    a.binary,
                    "verify",
                    "input.smv",
                    "--timeout",
                    "30",
                    "--log",
                    "solver.log",
                    *flags,
                ],
                cwd=folder,
                stdout=out,
                stderr=err,
                timeout=60,
            )
        write(
            folder / "record.json",
            dict(
                code=proc.returncode,
                flags=flags,
                answer=sha(folder / "answer"),
                raw=sha(folder / "solver.log"),
            ),
        )
    run = read(folder / "record.json")
    require(
        run["flags"] == flags
        and sha(folder / "answer") == run["answer"]
        and sha(folder / "solver.log") == run["raw"]
        and (folder / "input.smv").read_text() == base
        and read(folder / "input.smv.map.json") == params,
        "integrity",
    )
    result = read(folder / "answer")
    status = result["status"]
    require((run["code"] == 0) == status.startswith("completed-"), "exit")
    if status.startswith("completed-"):
        require(result["initial_states_nonempty"] is True, "initial")
        if mode in ("sat", "bdd"):
            got = {"reachable": "reach", "unreachable": "unreachable"}[
                result["reachability"]
            ]
        else:
            [r] = result["properties"]
            require(r["expression"] == "AG !bad", "formula")
            got = "unreachable" if r["value"] else "reach"
    elif result["initial_states_nonempty"] is False:
        got = "empty"
    elif status == "non-total-model":
        got = "dead"
    else:
        got = "unknown"
    expected = (
        "dead"
        if mode in ("original", "dynamic") and kind in ("dead", "partial-unreached")
        else want
    )
    return k, mode, dict(status=status, kind=kind, expected=expected, got=got)


def main(a):
    if not a.audit:
        a.out.mkdir()
    keys = read(a.source / "summary.json")["rows"]
    require(len(keys) == 256, "grid")
    modes = ("original", "dynamic", "sat", "bdd")
    rows = {}
    with ThreadPoolExecutor(7) as pool:
        for k, m, r in pool.map(lambda x: trial(a, x), product(sorted(keys), modes)):
            rows[k + "/" + m] = r
    summary = dict(
        binary=sha(a.binary),
        sample=sha(a.source / "summary.json"),
        total=len(rows),
        matrix=Counter(
            (k.split("/")[1] + "/" + r["kind"] + "/" + r["got"])
            for k, r in rows.items()
        ),
        unexpected={k: v for k, v in rows.items() if v["expected"] != v["got"]},
        statuses=Counter(
            (k.split("/")[1] + "/" + v["status"]) for k, v in rows.items()
        ),
    )
    p = a.out / "summary.json"
    if not a.audit:
        write(p, summary)
    require(read(p) == summary, "result")
    print(summary["statuses"], len(summary["unexpected"]))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("binary", "source", "out"):
        p.add_argument(k, type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
