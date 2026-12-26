"""Counterbalance paired whole-model CTL checks, changing only the selected delivery questions."""

import re
import resource
import shutil
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path[:0] = [str(D.parent / v) for v in ("v459", "v475", "v408")]
import scale459 as scale
from basis475 import expand, names
from primary408 import selected
from scale459 import PINS, dump, read, require, run_process, sha, stage


def order(k):
    _, form, variant, permission = k.split("-")
    require(permission == "write", "reader")
    return (
        ("all", "subset") if (form == "wide") == (variant == "K") else ("subset", "all")
    )


def inventory(g):
    return {k: y for k, _, y, _ in selected() if k.endswith("-write") and stage(k) == g}


def restore(values):
    out = {}
    for i in range(4):
        obj = f"object_{i}"
        plan = names(obj)
        out.update(expand(obj, {k: values[k] for k in plan}))
    return out


def one(d, src, b, k, y, audit):
    if not audit:
        d.mkdir()
    require(all((src / n).read_bytes() == v for n, v in y.items()), "YAML")
    smv = (src / "pair.smv").read_bytes()
    meta = (src / "pair.smv.map.json").read_bytes()
    for name, blob in [("pair.smv", smv), ("pair.smv.map.json", meta)]:
        if not audit:
            (d / name).write_bytes(blob)
        require((d / name).read_bytes() == blob, "fixed model")
    m = read(meta)
    props = {n: e for n, e in m["properties"].items() if n.startswith("no_delivery_")}
    subset = {n for i in range(4) for n in names(f"object_{i}")}
    require(
        len(props) == 128 and len(subset) == 80 and subset < props.keys(), "selection"
    )
    row = {"source": [sha(smv), sha(meta)], "schedule": list(order(k))}
    for group in order(k):
        chosen = {n: e for n, e in props.items() if group == "all" or n in subset}
        cmd = [
            str(b),
            "verify",
            "pair.smv",
            "--job-order",
            "--monolithic",
            "--large-bdd-tables",
            "--answers-only",
            "--timeout",
            "43200",
            "--log",
            group + ".log",
            *[p for n in chosen for p in ("--property", n)],
        ]
        log = d / (group + ".json")
        clock = d / (group + "-time.json")
        if not audit:
            dump(clock, {"cmd": cmd, **run_process(cmd, d, log, limit=43320)})
        rec = read(clock.read_bytes())
        require(
            rec.pop("cmd") == cmd and rec["log"] == sha(log.read_bytes()), "command"
        )
        row[group] = rec
        print(k, group, rec["elapsed_ms"], rec["exit"], flush=True)
        if rec["timeout"] or rec["exit"]:
            rec["unknown"] = (
                "timeout"
                if rec["timeout"] or b'"status": "timeout"' in log.read_bytes()
                else "exit"
            )
            continue
        r = read(log.read_bytes())
        require(
            r["initial_states_nonempty"]
            is r["ctl_initial_states_nonempty"]
            is r["answers_only"]
            is True
            and r["status"] == "completed-with-unknown-coverage"
            and r["selected_properties"] == chosen
            and not r["witnesses"],
            "domain",
        )
        answers = {p["expression"]: p["value"] for p in r["properties"]}
        require(
            len(r["properties"]) == len(answers) == len(chosen)
            and all(type(x) is bool for x in answers.values()),
            "answers",
        )
        solver = (d / (group + ".log")).read_bytes()
        [digest] = re.findall(rb"(?m)^job_order_sha256: ([a-f0-9]{64})$", solver)
        rec.update(
            order=digest.decode(),
            solver=sha(solver),
            values={n: answers[e] for n, e in chosen.items()},
        )
    if "values" in row["subset"]:
        path = d / "derived.json"
        start = time.perf_counter_ns()
        computed = restore(row["subset"]["values"])
        elapsed = time.perf_counter_ns() - start
        if not audit:
            dump(path, {"ns": elapsed, "values": computed})
        derived = read(path.read_bytes())
        require(derived["values"] == computed and derived["ns"] > 0, "derived")
        row["derive_ns"] = derived["ns"]
    return row


def check(g, doc):
    require(
        doc["tools"] == PINS and doc["rows"].keys() == inventory(g).keys(), "cohort"
    )
    forecast = scale.forecast()
    prior = scale.previous()
    totals = Counter()
    for k, r in doc["rows"].items():
        require(
            r["schedule"] == list(order(k))
            and len(r["source"]) == 2
            and all(len(bytes.fromhex(a)) == 32 for a in r["source"]),
            "binding",
        )
        for name in ("all", "subset"):
            c = r[name]
            require(c["elapsed_ms"] > 0 and c["rss_bytes"] > 0, "timing")
            if "unknown" in c:
                require((c["exit"] or c["timeout"]) and "values" not in c, "invalid")
                totals["unknown"] += 1
                continue
            require(
                not c["exit"]
                and not c["timeout"]
                and c["order"] == prior[k][1]["order"]
                and len(c["values"]) == (80 if name == "subset" else 128),
                "execution",
            )
        if all("values" in r[v] for v in ("all", "subset")):
            result = restore(r["subset"]["values"])
            require(result == r["all"]["values"] and r["derive_ns"] > 0, "projection")
            for i, entry in enumerate(forecast[k]):
                for phase, want in entry.items():
                    base = f"no_delivery_object_{i}_{phase}"
                    from basis475 import EXACT

                    got = "".join(
                        "0" if result[base + "_entry_" + suffix] else "1"
                        for suffix in EXACT
                    )
                    require(
                        got == want
                        and result[base + "_same_initial"]
                        and result[base] == ("1" not in want),
                        "forecast",
                    )
            totals.update(pairs=1, direct=80, derived=48, matching=128)
    print(g, totals, flush=True)
    return totals


def run(work, archive, b, g, audit):
    resource.setrlimit(resource.RLIMIT_AS, (5 << 30, 5 << 30))

    def tools():
        return [sha(t.read_bytes()) for t in (b, Path(shutil.which("NuSMV")))]

    require(tools() == PINS, "tool")
    for phase in scale.PHASES[: scale.PHASES.index(g)]:
        require(
            not check(phase, read((work / phase / "results.json").read_bytes()))[
                "unknown"
            ],
            "prior",
        )
    folder = work / g
    if not audit:
        folder.mkdir()
    models = inventory(g)
    rows = {}
    with ThreadPoolExecutor(6) as pool:
        tasks = {
            pool.submit(one, folder / k, archive / g / k, b, k, models[k], audit): k
            for k in sorted(
                models, key=lambda t: ("wide" not in t, -int(t.split("-")[0]), t)
            )
        }
        for task in as_completed(tasks):
            k = tasks[task]
            item = rows[k] = task.result()
            if not audit:
                dump(folder / k / "evidence.json", item)
            require(read((folder / k / "evidence.json").read_bytes()) == item, k)
    out = {"tools": tools(), "rows": rows}
    if not audit:
        dump(folder / "results.json", out)
    require(out == read((folder / "results.json").read_bytes()), "audit")
    check(g, out)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        print(
            sum(
                (check(g, read((D / f"{g}.json").read_bytes())) for g in scale.PHASES),
                Counter(),
            )
        )
    else:
        root, archive, b, g, *flags = sys.argv[1:]
        require(flags in ([], ["--audit"]), "arguments")
        run(Path(root), Path(archive), Path(b).resolve(), g, bool(flags))
