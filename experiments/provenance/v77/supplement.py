"""One-sided witness search. Never credit an unsuccessful search as a negative."""

from pathlib import Path
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import sys
from receipt77 import read, emit, require, digest, check_solver, cases, named, solve
import prefix


def paths(base, out, terms, stage, audit):
    m = read(base.with_suffix(".smv.map.json"))
    text = base.read_text()
    orders = prefix.schedules(m, text, None)
    if stage == "short":
        attempts = orders[:1]
    elif stage == "marker":
        r = m["lineage"]["via_receipt"]
        obj = next(o for o in m["objects"] if o["id"] == r["object"])
        # Restrict the positive probe to the selected source and receipt.
        group = {"obj": r["object"], "member": r["relative_path"]}
        orders = prefix.schedules(m, text, group)
        attempts = [
            (k, order)
            for k, order in orders
            if order[-1] == r["job"] and obj["job"] in order
        ][:1]
    elif stage == "free":
        attempts = [(max(40, min(128, orders[0][0] + 12 if orders else 64)), ())]
    else:
        raise ValueError(stage)
    evidence = []
    for i, (k, order) in enumerate(attempts):
        dest = out / str(i)
        code = prefix.compose(text, terms, order)
        commands = prefix.request(terms, k).replace("\nquit\n", "\nquit -x\n")
        cmd = dest / "commands"
        model = dest / "prefix.smv"
        log = dest / "result.log"
        if not audit:
            dest.mkdir(parents=True)
            model.write_text(code)
            cmd.write_text(commands)
            row = named.run_process(
                ["NuSMV", "-int"],
                dest,
                log,
                cmd,
                75 if stage in ("short", "marker") else 150,
            )
            emit(
                dest / "row.json",
                dict(row, commands=digest(cmd), model=digest(model), base=digest(base)),
            )
        r = read(dest / "row.json")
        require(
            model.read_text() == code
            and cmd.read_text() == commands
            and digest(base) == r["base"]
            and digest(log) == r["log"]
            and digest(cmd) == r["commands"]
            and digest(model) == r["model"],
            "prefix",
        )
        depths = prefix.decode(
            log.read_text(errors="replace"),
            terms,
            k,
            not r["exit"] and not r["timeout"],
        )
        evidence.append(
            dict(
                depths=depths,
                k=k,
                ms=r["elapsed_ms"],
                rss=r["rss_bytes"],
                timeout=r["timeout"],
                exit=r["exit"],
                log=r["log"],
            )
        )
    return evidence


def merge(d, work, parts):
    merged = {i: dict.fromkeys(terms, "unknown") for i, (_, terms) in work.items()}
    for phase in parts:
        rows = read(d / (phase + ".json"))
        for i, v in rows.items():
            if phase in ("short", "free"):
                answers = {
                    k: "reach"
                    for a in v
                    for k, j in a["depths"].items()
                    if j is not None
                }
                if answers:
                    answers["initial"] = "reach"
            else:
                answers = v["answer"]
            for k, status in answers.items():
                if status == "unknown":
                    continue
                require(
                    status in ("reach", "unreachable")
                    and merged[i][k] in ("unknown", status),
                    "conflict " + k,
                )
                merged[i][k] = status
    return merged


def main(root, d, stage, audit):
    check_solver()
    cohort, work = cases(root)
    require(cohort == read(d / "cohort.json"), "inputs")
    parts = ["sat", "backward"]
    if stage == "free":
        parts += ["short"]
    base = merge(d, work, parts)
    todo = {}
    for i, (_, q) in work.items():
        metrics = (
            ["inconsistent", "detached"]
            if stage == "induction"
            else ["receipt", "member"]
        )
        missing = {k: q[k] for k in metrics if k in q and base[i][k] == "unknown"}
        if missing:
            todo[i] = missing

    def go(i):
        model = work[i][0]
        dest = d / stage / i
        if stage == "induction":
            return solve(
                dest, model, dict(initial="TRUE", **todo[i]), "sat", 100, audit
            )
        return paths(model, dest, todo[i], stage, audit)

    keys = sorted(todo, key=lambda i: -work[i][0].stat().st_size)
    print(stage, len(keys), flush=True)
    with ThreadPoolExecutor(14) as pool:
        rows = dict(zip(keys, pool.map(go, keys), strict=True))
    emit(d / (stage + ".json"), rows)
    merged = merge(d, work, parts + [stage])
    for name in ["receipt", "inconsistent", "member", "detached"]:
        print(
            name,
            Counter(
                merged[v["alias"]][name]
                for v in cohort["external"].values()
                if name in merged[v["alias"]]
            ),
        )


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], sys.argv[4:] == ["--audit"])
