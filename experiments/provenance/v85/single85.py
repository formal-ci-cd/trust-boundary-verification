"""Select one placement at a time on the frozen synthetic v81 models."""

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
import argparse, json, sys

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v81"))
from batch81 import design, render, check_solver, emit, require, read, digest, build
import named


def ask(b, model, out, which, symbol, audit):
    cmd = [b, "verify", model.resolve(), "--timeout", "140", "--log", "verify.log"]
    cmd += ["--dynamic-reordering"] if which == "ctl" else ["--safety-only", which]
    log = out / "verify.log"
    raw = out / "answer.json"
    if not audit:
        out.mkdir()
        run = named.run_process(cmd, out, raw, None, 170)
        emit(
            out / "row.json",
            dict(
                args=list(map(str, cmd)),
                verify=digest(log) if log.exists() else None,
                **run,
            ),
        )
    r = read(out / "row.json")
    require(
        r["log"] == digest(raw)
        and r["args"] == list(map(str, cmd))
        and r["verify"] == (digest(log) if log.exists() else None),
        "verify record",
    )
    val = dict(target="unknown", aggregate="unknown", status="error", log=r["verify"])
    if r["exit"] or r["timeout"]:
        return val
    data = read(raw)
    require(
        data["initial_states_nonempty"] is True and data["exit_code"] == 0, "initial"
    )
    val["status"] = data["status"]
    if which == "ctl":
        text = log.read_text()
        require(
            data["status"].startswith("completed-")
            and data["ctl_initial_states_nonempty"] is True
            and "No deadlock state exists" in text
            and text.startswith("command: NuSMV -dynamic -ctt "),
            "CTL",
        )

        def decode(sym):
            [bit] = [
                p["value"]
                for p in data["properties"]
                if p["expression"] == "AG !" + sym
            ]
            require(type(bit) is bool, "truth")
            return "unreachable" if bit else "reach"

        val.update(target=decode(symbol), aggregate=decode("run_pair_placement"))
    else:
        require(
            data["mode"] == which
            and data["property"] == "no_run_pair_selected"
            and data["expression"] == "AG !" + symbol
            and data["status"] == "completed-safety-only"
            and data["reachability"] in ("reachable", "unreachable"),
            "safety primary",
        )
        val.update(
            target="reach" if data["reachability"] == "reachable" else "unreachable"
        )
    return val


def main(a):
    b = a.binary.resolve()
    d = a.dest
    check_solver()
    plan = dict(design())
    frozen = read(V / "v81/summary.json")
    for f in ("grid/records.json", "full-grid/rows.json"):
        require(digest(a.source / f) == frozen["evidence"][f], "inputs")
    data = read(a.source / "grid/records.json")
    full = read(a.source / "full-grid/rows.json")
    require(plan.keys() == data.keys() == full.keys(), "same cases")
    out = d / ("pilot" if a.pilot else "grid")
    if not a.audit:
        out.mkdir()
    keys = [
        k
        for i, k in enumerate(data)
        if not a.pilot
        or i % 1536
        in (0, 2, 16, 32, 96, 192, 245, 342, 541, 742, 819, 920, 1152, 1294, 1440, 1535)
    ]
    tasks = [(k, index) for k in keys for index in range(2)]
    version = digest(b)
    emit(
        out / "plan.json",
        dict(
            binary=version, keys=keys, answers=frozen["evidence"]["grid/records.json"]
        ),
    )

    def one(k, index):
        record = data[k]
        prior = a.source / "grid" / k / "pair.smv.map.json"
        require(digest(prior) == record["mapping"], "map")
        base = read(prior)
        [p] = [
            p
            for p in base["run_pair"]["placements"]
            if p["receipt"]["object"] == f"object_{index}"
        ]
        r = p["receipt"]
        require(
            (r["job"], r["object"], r["relative_path"])
            == (2, "object_" + str(index), "sample.txt")
            and r["step"] in (1, 3),
            "key",
        )
        args = [
            "--trace-lineage",
            r["object"] + ":" + r["relative_path"],
            "--lineage-receipt",
            f"{r['job']}:{r['step']}",
            "--lineage-destination",
            r["destination"],
        ]
        folder = out / k / str(index)
        inputs = render(plan[k]["options"])
        require(
            all(
                (a.source / "grid" / k / n).read_bytes() == v for n, v in inputs.items()
            ),
            "identical yaml",
        )
        m = build(b, folder, inputs, a.audit, args)
        if isinstance(m, str):
            return dict(status=m)
        target = m["run_pair"]["selected"]
        require(
            m["lineage"]["via_receipt"] == r
            and m["run_pair"]["placements"] == base["run_pair"]["placements"]
            and m["member_receipts"] == base["member_receipts"]
            and target == p["placed"],
            "same identity",
        )
        require(
            m["primary_property"] == "no_run_pair_selected"
            and m["properties"]["no_run_pair_selected"] == "AG !" + target,
            "primary",
        )
        model = folder / "pair.smv"
        answers = {
            method: ask(b, model, folder / method, method, target, a.audit)
            for method in (["ctl", "sat", "bdd"] if a.pilot else ["ctl"])
        }
        expected = record["answers"][("first", "second")[index]]
        aggregate = full[k]["answer"]
        errors = [w for w, v in answers.items() if v["target"] != expected]
        if answers["ctl"]["aggregate"] != aggregate:
            errors.append("aggregate")
        return dict(
            status="tested",
            model=digest(model),
            mapping=digest(folder / "pair.smv.map.json"),
            answers=answers,
            expected=expected,
            aggregate=aggregate,
            errors=errors,
        )

    results = {}
    print(len(tasks), flush=True)
    with ThreadPoolExecutor(a.workers) as pool:
        poolmap = {pool.submit(one, k, i): k + "-" + str(i) for k, i in tasks}
        for n, f in enumerate(as_completed(poolmap), 1):
            results[poolmap[f]] = f.result()
            if n % 256 == 0:
                print(n, Counter(r["status"] for r in results.values()), flush=True)
    emit(out / "rows.json", results)
    require(digest(b) == version, "binary")
    print(
        Counter((v.get("aggregate"), v.get("expected")) for v in results.values()),
        Counter(t for v in results.values() for t in v.get("errors", [v["status"]])),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("binary", "source", "dest"):
        p.add_argument(k, type=Path)
    p.add_argument("--pilot", action="store_true")
    p.add_argument("--audit", action="store_true")
    p.add_argument("--workers", type=int, default=12)
    main(p.parse_args())
