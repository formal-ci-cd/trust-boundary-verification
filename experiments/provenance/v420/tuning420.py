"""Factor two BDD parameters on pinned models. No AG-only option or CTL reduction."""

import re
import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v407"))
from profile407 import (
    BASE,
    commands,
    dump,
    expectation,
    profile,
    queries,
    read,
    require,
    run_process,
    sha,
    source,
)

CONF = {
    "base": (699050, 419430),
    "memo": (4194304, 419430),
    "table": (699050, 4194304),
    "both": (4194304, 4194304),
}
LABELS = ["Hard limit for cache size", "Limit for fast unique table growth"]
STATS = [
    "Number of cache entries",
    "Number of cache look-ups",
    "Number of cache hits",
    "Number of cache collisions",
    "Garbage collections so far",
    "Time for garbage collection",
    "Peak number of nodes",
    "Memory in use",
    "Number of buckets in unique table",
]
SIZES = {
    "pilot": ([10], 180),
    "medium": ([22], 1200),
    "holdout": ([31], 3600),
    "large": ([40, 48], 43200),
}


def script(tag):
    labels, base = commands("reachable")
    intro = "".join(
        f'set "BDD.{n}" {v}\n' for n, v in zip(LABELS, CONF[tag], strict=True)
    )
    text = (
        intro
        + "set_bdd_parameters -s\n"
        + base.decode().replace("quit -x", "print_bdd_stats\nquit -x")
    )
    return labels, text.encode()


def extract(text, tag):
    stats = {}
    for name in LABELS + STATS:
        a, b = re.findall(
            "(?m)^" + re.escape(name) + r": ([0-9.]+)(?: sec)?[ \t]*$", text
        )
        if name in LABELS:
            require(int(a) == int(b) == CONF[tag][LABELS.index(name)], "tuning")
        stats[name] = float(b) if "." in b else int(b)
    require(
        0 < stats["Number of cache hits"] <= stats["Number of cache look-ups"], "counts"
    )
    return stats


def one(d, refs, models, k, tag, limit, audit):
    old = source()["rows"][k]
    ref = refs / ("pilot" if k.startswith("10-") else "full") / k
    smv = (ref / "probe.smv").read_bytes()
    order = (ref / "byjob.ord").read_bytes()
    mapping = (models / k / "pair.smv.map.json").read_bytes()
    require(
        [sha(smv), sha(order), sha(mapping)]
        == [old["full"]["probe"], old["order"], old["map"]],
        "input",
    )
    m = read(mapping)
    props = queries(m)
    for n in (
        "no_denied_artifact_available",
        "no_denied_artifact_restored_contents_write",
    ):
        props[n] = m["properties"][n]
    require(
        smv.endswith(
            b"CTLSPEC FALSE;\n"
            + b"".join(f"CTLSPEC {q};\n".encode() for q in props.values())
        ),
        "queries",
    )
    labels, control = script(tag)
    files = {"control.txt": control, "probe.smv": smv, "byjob.ord": order}
    cmd = ["NuSMV", "-dcx", "-mono", "-i", "byjob.ord", "-int"]
    log = d / "solver.log"
    if not audit:
        d.mkdir()
        for n, v in files.items():
            (d / n).write_bytes(v)
        dump(
            d / "call.json",
            {"cmd": cmd, **run_process(cmd, d, log, d / "control.txt", limit=limit)},
        )
    obs = read((d / "call.json").read_bytes())
    require(
        obs["cmd"] == cmd
        and all((d / n).read_bytes() == v for n, v in files.items())
        and obs["log"] == sha(log.read_bytes()),
        "files",
    )
    obs.update(script=sha(control), order=sha(order), model=sha(smv))
    if obs["exit"] or obs["timeout"]:
        obs["unknown"] = "timeout" if obs["timeout"] else "exit"
        return obs
    require((d / "actual.ord").read_bytes() == order, "encoding order")
    text = log.read_text()
    obs["stats"] = extract(text, tag)
    obs["answers"], obs["phases"] = profile(text, labels, props, k)
    return obs


def panel(group, modes):
    return {
        k + "_" + tag: (k, tag)
        for n in SIZES[group][0]
        for tag in modes
        for k in (f"{n}-wide-K", f"{n}-wide-R")
    }


def validate(doc, group, modes):
    cases = panel(group, modes)
    require(
        doc["source"] == BASE
        and doc["solver"] == source()["tools"][1]
        and doc["limit"] == SIZES[group][1]
        and doc["rows"].keys() == cases.keys(),
        "panel",
    )
    times = {tag: [] for tag in modes}
    for name, (k, tag) in cases.items():
        r = doc["rows"][name]
        old = source()["rows"][k]
        require(
            r["script"] == sha(script(tag)[1])
            and r["order"] == old["order"]
            and r["model"] == old["full"]["probe"]
            and r["elapsed_ms"] > 0
            and r["rss_bytes"] > 0,
            "source",
        )
        if "unknown" in r:
            require(
                group != "pilot" and "answers" not in r and (r["timeout"] or r["exit"]),
                "missing",
            )
            continue
        require(
            [r["stats"][n] for n in LABELS] == list(CONF[tag])
            and not r["timeout"]
            and r["exit"] == 0
            and r["answers"] == expectation(k)
            and all(type(v) is bool for v in r["answers"].values()),
            "answers",
        )
        require(
            r["phases"].keys()
            == set(r["answers"]) | {"start", "build", "reachable", "total", "initial"}
            and -4
            <= r["cpu_ms"] - sum(r["phases"].values())
            <= max(2000, r["cpu_ms"] * 0.05),
            "CPU",
        )
        times[tag].append(r["elapsed_ms"])
    best = sorted(
        (max(values), tag)
        for tag, values in times.items()
        if len(values) == 2 * len(SIZES[group][0])
    )
    print(group, best, flush=True)
    return best


def series(root, group, run=None):
    modes = list(CONF)
    for name in SIZES:
        if name == group and run is not None:
            run(modes)
        src = root / (name + ".json") if run is None else root / name / "results.json"
        ranking = validate(read(src.read_bytes()), name, modes)
        if name == group:
            return
        if name == "medium":
            winners = [tag for _, tag in ranking if tag != "base"]
            require(
                "base" in {tag for _, tag in ranking} and winners,
                "no valid pair",
            )
            modes = ["base", winners[0]]
        if name == "holdout":
            require(
                len(ranking) == 2
                and ranking[0][1] != "base"
                and ranking[0][0] < ranking[1][0],
                "no benefit",
            )
            modes = [ranking[0][1]]


def main(root, refs, models, group, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    solver = sha(Path(shutil.which("NuSMV")).read_bytes())
    require(solver == source()["tools"][1] and group in SIZES, "environment")

    def batch(modes):
        d = root / group
        if not audit:
            d.mkdir()
        rows = {}
        limit = SIZES[group][1]
        with ThreadPoolExecutor(6) as pool:
            tasks = {
                pool.submit(one, d / name, refs, models, k, tag, limit, audit): name
                for name, (k, tag) in panel(group, modes).items()
            }
            for task in as_completed(tasks):
                name = tasks[task]
                r = rows[name] = task.result()
                print(name, r.get("unknown", "ok"), r["elapsed_ms"], flush=True)
        doc = {"source": BASE, "solver": solver, "limit": limit, "rows": rows}
        if not audit:
            dump(d / "results.json", doc)
        require(read((d / "results.json").read_bytes()) == doc, "roundtrip")

    series(root, group, batch)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        main(*map(Path, sys.argv[1:4]), sys.argv[4], "--audit" in sys.argv)
    else:
        series(D, "large" if (D / "large.json").exists() else "holdout")
