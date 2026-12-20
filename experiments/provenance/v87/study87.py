"""Length-only holdout of the two-job fixture family. Never consume a user model."""

import sys, time, argparse, itertools
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v83"))
from replay import validate, read, emit, require, digest, execute, inspect, certify
from scale import verify, build, fixture, reference, sha, LENGTHS
from extend import label

LEVELS = (2, 7, 13, 28, 41, 72, 104, 132, 164, 196, 228, 257)


def cases():
    require(not set(LEVELS).intersection(LENGTHS), "training lengths")
    for n, pos, source, enabled in itertools.product(
        LEVELS,
        ("source", "reader"),
        ("artifact", "cache-main", "cache-pr"),
        (True, False),
    ):
        x = dict(
            medium="artifact" if source == "artifact" else "cache",
            origin="main" if source == "cache-main" else "fork",
            label="amber",
            create=True,
            save=True,
            enabled=True,
            receive=enabled,
            permission="read",
            after="delete",
        )
        files = fixture(x)
        name = pos + ".yml"
        files[name] = files[name].replace(
            b"    steps:\n",
            b"    steps:\n" + b"      - run: echo tick > scratch.txt\n" * n,
        )
        yield (
            f"{n:03d}-{pos}-{source}-{int(enabled)}",
            files,
            dict(
                n=n,
                pos=pos,
                inputs={f: sha(v) for f, v in files.items()},
                expect="reach" if reference(x)["place"] else "unreachable",
            ),
        )


def bounded(model, m, d, audit):
    n0, n1 = [len(j["steps"]) for j in m["ir"]["jobs"]]
    n0 += 1
    depth = n0 + n1
    cache = m["objects"][0]["cache"]
    pick = f' -c "version_j0_s{n0 - 2} = version_j1_s{n1 - 2}"' if cache else ""
    choice = "" if cache else f" & (pc_j1 = s{n1 - 2} -> choice_j1_s{n1 - 2} = 1)"
    start = f"read_model -i {model.resolve()}\ngo_bmc\n"
    sim = (
        start
        + f'bmc_pick_state{pick}\nbmc_inc_simulate -k {n0} -t "actor = 1 & cancel_job = 0"\nbmc_inc_simulate -k {n1} -t "actor = 2 & cancel_job = 0{choice}"\nshow_traces -o trace.xml -p 4\nquit -x\n'
    )
    _, a = execute(d, "simulate", sim, 900, audit)
    row = {"simulation": a, "answer": "unknown"}
    if a["exit"] or a["timeout"]:
        return row
    xml = d / "trace.xml"
    hit = inspect(xml, model, m, n0, n1)
    replay = (
        start
        + "echo BEGIN\nread_trace trace.xml\nexecute_traces -v -e sat\necho COMPLETE\nquit -x\n"
    )
    log, b = execute(d, "execute", replay, 900, audit)
    valid = certify.accepts(log, b, depth)
    row.update(replay=b, xml=digest(xml), valid=valid, depth=depth)
    if hit and valid:
        row["answer"] = "reach"
    return row


def main(a):
    validate(a.binary)
    d = a.root
    all_inputs = {k: (f, r) for k, f, r in cases()}
    plan = {k: r for k, (f, r) in all_inputs.items()}
    if a.stage == "freeze":
        emit(d / "plan.json", plan)
        print(digest(d / "plan.json"), len(plan))
        return
    require(plan == read(d / "plan.json") and digest(d / "plan.json") == a.pin, "fixed")
    names = list(plan)
    if a.pilot:
        names = [k for k in names if plan[k]["n"] in (2, 7)]
    names.sort(key=lambda k: -plan[k]["n"])
    folder = d / ("pilot-" + a.stage if a.pilot else a.stage)
    if not a.audit:
        folder.mkdir()
    models = None if a.stage == "models" else read(d / "models/rows.json")

    def go(k):
        src = d / "models" / k
        model = src / "pair.smv"
        mapping = src / "pair.smv.map.json"
        if a.stage == "models":
            m = build(
                a.binary.resolve(),
                src,
                all_inputs[k][0],
                a.audit,
                ["--step-limit", "259"],
            )
            require(isinstance(m, dict), "compile")
            require(
                [len(j["steps"]) for j in m["ir"]["jobs"]]
                == [
                    2 + (plan[k]["n"] if plan[k]["pos"] == s else 0)
                    for s in ("source", "reader")
                ],
                "truncation",
            )
            require(m["primary_property"] == "no_run_pair_placement", "target")
            return dict(model=digest(model), mapping=digest(mapping))
        out = folder / k
        require(
            models[k]["model"] == digest(model)
            and models[k]["mapping"] == digest(mapping),
            "material",
        )
        before = time.monotonic()
        if not a.audit:
            out.mkdir()
        method = "sat" if a.stage == "combined" else "bdd"
        r = verify(
            a.binary.resolve(),
            model,
            out / "direct",
            method,
            300 if method == "sat" else 10800,
            a.audit,
            8,
        )
        r["reason"] = label(out / "direct")
        if a.stage == "combined" and r["reason"] in ("timeout", "inconclusive"):
            require(r["answer"] == "unknown", "status")
            augmented = bounded(model, read(mapping), out, a.audit)
            r.update(aux=augmented, answer=augmented["answer"])
        if not a.audit:
            emit(out / "elapsed.json", round((time.monotonic() - before) * 1000, 3))
        r["total_ms"] = read(out / "elapsed.json")
        r["match"] = r["answer"] == plan[k]["expect"]
        return r

    results = {}
    print(a.stage, len(names), flush=True)
    with ThreadPoolExecutor(a.workers) as pool:
        tasks = {pool.submit(go, k): k for k in names}
        for i, f in enumerate(as_completed(tasks), 1):
            results[tasks[f]] = f.result()
            if i % 6 == 0:
                print(
                    time.strftime("%H:%M:%S"),
                    i,
                    Counter(v.get("answer") for v in results.values()),
                    flush=True,
                )
    emit(folder / "rows.json", results)
    print(Counter(v.get("match") for v in results.values()), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for n in ("binary", "root"):
        p.add_argument(n, type=Path)
    p.add_argument("stage", choices=("freeze", "models", "combined", "bdd"))
    p.add_argument("--pin")
    p.add_argument("--workers", type=int, default=12)
    p.add_argument("--audit", action="store_true")
    p.add_argument("--pilot", action="store_true")
    main(p.parse_args())
