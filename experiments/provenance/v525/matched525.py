"""Keep a common complete sender trace and compare three receiver-side interventions."""

import gzip
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from tempfile import TemporaryDirectory

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / x) for x in ("v524", "v510", "v490")]
from archive490 import delta, expand, fingerprint
from control524 import MODES, PINS, encode, group, load, read, require, sha
from entry510 import (
    complete_log,
    completion,
    frames,
    preserves,
    replay,
    run_process,
    xml,
)


def schedule(edges, fixed):
    ids = [i for i in range(1, 5) for _ in range(3)] + [0] * 3 + list(range(1, 5))
    owner = 0
    for j, e in enumerate(edges, 5):
        ids += [j] * (4 if not e else 1)
        if not e and fixed:
            owner = j

    def select(j, choice=0):
        return {
            "actor": str(j + 1),
            "operation_success": "TRUE",
            "cancel_job": "0",
            "choice_j9_s0": "0",
            "choice_j10_s0": str(choice),
            **{f"artifact_delete_j{t}_s1": str(fixed).upper() for t in range(1, 9)},
        }

    return (
        [select(j) for j in ids],
        owner,
        [select(9), select(10), select(10, owner + 1)],
    )


def terminal(raw, mode):
    assertion = ("!" if mode != "base" else "") + "pr_artifact_boundary"
    return (
        raw
        + f"\nINVAR ((pc_j9 = skipped & pc_j10 in {{done, skipped}}) -> {assertion})\n".encode()
    )


def measure(task, src, prior, tag, edges, fixed):
    send, _, receive = schedule(edges, fixed)
    head = []
    branches = {}
    for mode in MODES:
        name = f"{tag}-{mode}"
        d = task / mode
        d.mkdir(parents=True)
        raw = (src / name / "pair.smv").read_bytes()
        require(sha(raw) == prior[name]["raw"], name)
        m = read((src / name / "pair.smv.map.json").read_bytes())
        require(
            m["properties"]["no_pr_artifact_boundary"] == "AG !pr_artifact_boundary",
            name,
        )
        (d / "all.smv").write_bytes(raw)
        recv = receive[: 2 if mode == "skip" else 3]
        us = send + recv
        xs = (head if head else [{} for _ in range(len(send) + 1)]) + [{} for _ in recv]
        xml(d / "route.xml", xs, us)
        cmd = d / "schedule"
        cmd.write_bytes(completion("route"))
        log = d / "check.log"
        require(
            all(
                x["received"]
                == f"object_receipt_{int(x['object'][7:]) + 9 * (x['job'] - 9)}"
                for x in m["object_receipts"]
            ),
            name,
        )
        r = run_process(["NuSMV", "-int"], d, log, cmd, limit=600)
        (d / "completion.json").write_bytes(encode(r))
        require(not r["timeout"] and not r["exit"], name)
        complete_log(log.read_text(), len(xs))
        ys, vs = frames((d / "route-full.xml").read_bytes(), m, True)
        preserves((xs, us), (ys, vs))
        if not head:
            head = ys[: len(send) + 1]
        require(head == ys[: len(send) + 1] and vs == us, name)
        restricted = terminal(raw, mode)
        with TemporaryDirectory(dir=d) as w:
            path = Path(w)
            (path / "pair.smv").write_bytes(restricted)
            proof = replay(path, ys, us, False)
        branches[mode] = {
            "model": sha(raw),
            "control": sha(restricted),
            "log": r["log"],
            "seed": sha((d / "route.xml").read_bytes()),
            "command": sha(cmd.read_bytes()),
            "elapsed_ms": r["elapsed_ms"],
            "cert": proof[:2],
            "tail": delta(ys[len(send) :]),
        }
    return {"states": delta(head), "branches": branches}


def check(g, doc):
    tasks = group(g)
    prior = load(V / f"v524/{g}.json.gz")["rows"]
    require(
        doc["plan"] == sha((D / "plan.md").read_bytes())
        and doc["solver"] == PINS[1]
        and doc["rows"].keys() == tasks.keys(),
        g,
    )
    count = Counter()
    for tag, (e, f) in tasks.items():
        r = doc["rows"][tag]
        xs = expand(r["states"])
        actions, owner, recv = schedule(e, f)
        require(
            len(xs) == len(actions) + 1
            and all(len(x) == 261 for x in xs)
            and len(actions[0]) == 13,
            tag,
        )
        require(
            xs[14]["object_0"] == "FALSE"
            and xs[15]["object_0"] == "TRUE"
            and all(xs[15][f"artifact_pending_j{j}_s1"] == "TRUE" for j in range(1, 5)),
            tag,
        )
        require(
            all(xs[-1][f"pc_j{j}"] == "failed" for j in range(1, 5))
            and all(xs[-1][f"pc_j{j}"] == "waiting" for j in (9, 10)),
            tag,
        )
        require(
            [i for i in range(9) if xs[-1][f"object_{i}"] == "TRUE"] == [owner]
            and set(r["branches"]) == set(MODES),
            tag,
        )
        count.update(groups=1, other=int(bool(owner)), sender_steps=len(actions))
        for mode, row in r["branches"].items():
            if tag == "17be-always" and mode == "base":
                require(
                    row["seed"]
                    == "564be9739c58baeb547288cb73d24b5e64b7d539a88fa6765811a4bf3026382f"
                    and row["command"]
                    == "9fa21f189bee94cad3f30b0dd8c83601ed3aa62c75b8cd93cb96cba5bf3f0059"
                    and row["model"]
                    == "86641e377481758b8cb63169c7db7872513798084babed09eff34bb188539c8b",
                    "repeat identity",
                )
            base = prior[f"{tag}-{mode}"]
            tail = expand(row["tail"])
            steps = actions + recv[: 2 if mode == "skip" else 3]
            require(
                row["model"] == base["raw"]
                and base["positive"]["no_pr_artifact_boundary"] == (mode == "base"),
                tag,
            )
            require(
                tail[0] == xs[-1]
                and len(tail) == len(steps) - len(actions) + 1
                and fingerprint(xs[:-1] + tail, steps) == row["cert"][0],
                tag,
            )
            final = tail[-1]
            require(
                final["pc_j9"] == "skipped"
                and final["pc_j10"] == ("skipped" if mode == "skip" else "done"),
                tag,
            )
            selected = [
                k
                for k, v in final.items()
                if k.endswith("_pr_restored") and v == "TRUE"
            ]
            require(
                selected
                == (
                    []
                    if mode == "skip"
                    else [f"object_receipt_{owner + 9}_pr_restored"]
                ),
                tag,
            )
            count.update(paths=1, steps=len(steps))
    print(g, count, flush=True)
    return count


def run(root, src, g):
    require(sha(Path(shutil.which("NuSMV")).read_bytes()) == PINS[1], "solver")
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    if g == "rest":
        require(check("pilot", load(root / "pilot.json.gz"))["groups"] == 10, "pilot")
    prior = load(V / f"v524/{g}.json.gz")["rows"]
    rows = {}
    with ThreadPoolExecutor(10) as pool:
        jobs = {
            pool.submit(measure, root / g / n, src / g, prior, n, *args): n
            for n, args in group(g).items()
        }
        for fut in as_completed(jobs):
            tag = jobs[fut]
            rows[tag] = fut.result()
            (root / g / tag / "record.json").write_bytes(encode(rows[tag]))
    doc = {"solver": PINS[1], "plan": sha((D / "plan.md").read_bytes()), "rows": rows}
    p = root / f"{g}.json.gz"
    with p.open("xb") as out:
        out.write(gzip.compress(encode(doc), mtime=0))
    check(g, load(p))


if __name__ == "__main__":
    if len(sys.argv) == 1:
        for g in ("pilot", "rest"):
            check(g, load(D / f"{g}.json.gz"))
    else:
        root, src, g = sys.argv[1:]
        run(Path(root), Path(src), g)
