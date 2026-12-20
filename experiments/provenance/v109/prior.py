"""Read-only past-state monitor. Generated SMV alone is extended in a fresh folder."""

from pathlib import Path
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import sys, resource, threading, argparse, time

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v101"))
from stages import require, read, digest, emit, solve, check_solver
from trace79 import atom


def instrument(path, meta):
    body = path.read_text().split("\nCTLSPEC ")[0]
    require("obs109_" not in body and "CTLSPEC" not in body, "source")
    pair = meta["run_pair"]
    [p] = [
        x
        for x in pair["placements"]
        if pair.get("selected", x["placed"]) == x["placed"]
    ]
    key = p["receipt"]
    [r] = [x for x in meta["member_receipts"] if x["received"] == p["member_receipt"]]
    require(all(r[n] == v for n, v in key.items()), "receipt")

    def match(m):
        return (m["object"], m["relative_path"]) == (
            key["object"],
            key["relative_path"],
        )

    [member] = [m for m in meta["members"] if match(m)]
    others = [m for m in meta["members"] if not match(m)]
    require(len(others) <= 1 and pair["from"] == 0 and pair["to"] == 1, "suite")
    code = body
    for name, m in zip(["obs109_prior", "obs109_other"], [member, *others]):
        live = " & ".join(
            [
                "event_r0 = " + atom("pull_request"),
                "fork_r0",
                m["object"],
                m["presence"],
                m["origin"],
            ]
        )
        code += f"\nVAR\n  {name} : boolean;\nASSIGN\n  init({name}) := FALSE;\n  next({name}) := ({name} | ({live}));\n"
    history = p["pr_placed"]
    member_write = r["scoped_write"]["contents"]
    q = dict(
        initial="TRUE",
        placed="pr_placement",
        write="pr_placement_contents_write",
        missing="(pr_placement & !obs109_prior)",
        unlinked=f"(pr_placement & !({p['placed']} & {history} & {r['received']} & {r['untrusted']}))",
        wrong_right=f"(pr_placement_contents_write xor ({history} & {member_write}))",
    )
    if others:
        q["swapped"] = "(pr_placement & !obs109_other)"
    return code, q


def main(a):
    check_solver()
    threading.stack_size(4 << 20)
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    long = a.section == "long"
    src = a.archive / ("stage102/models" if long else "stage101/" + a.section)
    ref = read(V / "v101/summary.json")
    pin = (
        "57b39d94f7faa55c904fe0662c6fa82b3d27adfad0b9907bd3c423e7af029a84"
        if long
        else ref["hashes"][a.section]
    )
    require(digest(src / "rows.json") == pin, "archive")
    rows = read(src / "rows.json")
    expected = read(a.archive / "stage102/coi/rows.json") if long else rows
    out = a.root / (("pilot-" if a.small else "") + a.section)
    if not a.audit:
        out.mkdir()

    def work(k):
        m = src / k / "pair.smv"
        j = m.with_suffix(".smv.map.json")
        require(
            digest(m) == rows[k]["model"] and digest(j) == rows[k]["mapping"], "model"
        )
        body, terms = instrument(m, read(j))
        base = out / k
        instrumented = base / "prior.smv"
        if not a.audit:
            base.mkdir()
            instrumented.write_text(body)
        require(instrumented.read_text() == body, "fresh symbols only")
        reply = solve(
            base / "check",
            instrumented,
            terms,
            "backward",
            600 if long else 150,
            a.audit,
        )
        v = reply["answer"]
        prior = expected[k]["result" if long else "full"]
        targets = dict(
            initial="reach",
            placed=prior[2],
            write=prior[3],
            missing="unreachable",
            unlinked="unreachable",
            wrong_right="unreachable",
        )
        return dict(
            model=digest(instrumented),
            outcome=reply,
            expected=targets,
            match=all(v[t] == goal for t, goal in targets.items()),
        )

    keys = list(rows)
    if a.small:
        keys = [
            keys[i]
            for i in sorted(
                set(
                    [
                        0,
                        1,
                        len(keys) // 2,
                        len(keys) - 1,
                        next(
                            i
                            for i, k in enumerate(keys)
                            if expected[k]["result" if long else "full"][3] == "reach"
                        ),
                    ]
                )
            )
        ]
    if long:
        keys.sort(key=lambda k: -(src / k / "pair.smv").stat().st_size)
    results = {}
    with ThreadPoolExecutor(a.workers) as pool:
        tasks = {pool.submit(work, k): k for k in keys}
        for i, f in enumerate(as_completed(tasks), 1):
            results[tasks[f]] = f.result()
            if i % (4 if long else 128) == 0:
                print(
                    time.strftime("%X"),
                    i,
                    Counter(r["match"] for r in results.values()),
                    flush=True,
                )
    emit(out / "rows.json", results)
    print(a.section, len(results), Counter(r["match"] for r in results.values()))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("archive", "root"):
        p.add_argument(k, type=Path)
    p.add_argument("section", choices=("long", "base", "revision", "jobs"))
    p.add_argument("--workers", type=int, default=12)
    for k in ("small", "audit"):
        p.add_argument("--" + k, action="store_true")
    main(p.parse_args())
