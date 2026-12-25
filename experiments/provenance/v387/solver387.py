"""Same model and variable order, controlled differences in transition partitioning."""

import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v328"))
from test328 import (
    dump,
    frozen,
    parse,
    queries,
    read,
    require,
    run_process,
    select,
    sha,
)

BASE = "f8807cd55e4010ae6ce4b05db4466246f51b013fe6180d94fc86471612d5e8fa"
PARTITIONS = {
    "default": [],
    "mono": ["-mono"],
    "fine": ["-thresh", "100"],
    "coarse": ["-thresh", "10000"],
    "large": ["-thresh", "100000"],
    "iwls": ["-iwls95", "1000"],
}
FLAGS = {
    m + name: args + opts
    for name, args in PARTITIONS.items()
    for m, opts in [("forward-", []), ("backward-", ["-df"])]
}
LEVELS = {"pilot": ([10], 180), "medium": ([22], 1200), "large": ([31, 40, 48], 43200)}


def source():
    raw = (HERE.parent / "v332/complete.json").read_bytes()
    require(sha(raw) == BASE, "prior snapshot")
    return read(raw)


def expectation(k):
    trial = source()["rows"][k]
    want = select(k[-1])
    for name in (
        "no_denied_artifact_available",
        "no_denied_artifact_restored_contents_write",
    ):
        want[name] = True
    require(len(want) == 29 and trial["compact"]["answers"] == want, "frozen answers")
    if "answers" in trial["full"]:
        require(trial["full"]["answers"] == want, "full model evidence")
    return want


def jobs(level, strategy):
    return [
        (f"{n}-wide-{kind}", tag)
        for n in LEVELS[level][0]
        for tag in strategy
        for kind in "KR"
    ]


def rank(data, level, strategy):
    require(
        data["baseline"] == BASE
        and data["level"] == level
        and data["solver"] == source()["tools"][1]
        and data["limit"] == LEVELS[level][1],
        "scope",
    )
    rows = data["results"]
    require(rows.keys() == {k + "_" + t for k, t in jobs(level, strategy)}, "inventory")
    elapsed = {t: [] for t in strategy}
    states = Counter()
    for name, r in sorted(rows.items()):
        k, t = name.split("_")
        original = source()["rows"][k]
        require(
            r["flags"] == FLAGS[t]
            and r["probe"] == original["full"]["probe"]
            and r["order"] == original["order"],
            "inputs",
        )
        require(
            len(bytes.fromhex(r["log"])) == 32
            and r["elapsed_ms"] > 0
            and r["rss_bytes"] > 0,
            "measured",
        )
        if "unknown" in r:
            require(
                "answers" not in r and r["unknown"] in {"timeout", "exit", "response"},
                "no answers",
            )
            require(
                r["unknown"]
                == ("timeout" if r["timeout"] else "exit" if r["exit"] else "response"),
                "stage",
            )
            states[r["unknown"]] += 1
            continue
        require(
            r["answers"] == expectation(k)
            and all(type(v) is bool for v in r["answers"].values())
            and not r["timeout"]
            and r["exit"] == 0,
            (name, "disagreement"),
        )
        states["complete"] += 1
        elapsed[t].append(r["elapsed_ms"])
    ranking = sorted(
        (max(v), t) for t, v in elapsed.items() if len(v) == 2 * len(LEVELS[level][0])
    )
    print(level, dict(states), ranking, flush=True)
    return [t for _, t in ranking]


def one(root, refs, models, k, t, limit, audit):
    d = root / (k + "_" + t)
    ref = refs / ("pilot" if k.startswith("10-") else "full") / k
    info = source()["rows"][k]
    meta = (models / k / "pair.smv.map.json").read_bytes()
    require(sha(meta) == info["map"], "map")
    m = read(meta)
    props = queries(m)
    for label in (
        "no_denied_artifact_available",
        "no_denied_artifact_restored_contents_write",
    ):
        props[label] = m["properties"][label]
    raw = (ref / "probe.smv").read_bytes()
    order = (ref / "byjob.ord").read_bytes()
    require(
        sha(raw) == info["full"]["probe"] and sha(order) == info["order"], "probe/order"
    )
    expected = b"CTLSPEC FALSE;\n" + b"".join(
        f"CTLSPEC {v};\n".encode() for v in props.values()
    )
    require(raw.endswith(expected) and len(props) == 29, "properties")
    cmd = ["NuSMV", "-ctt", "-dcx", "-i", "byjob.ord", *FLAGS[t], "probe.smv"]
    log = d / "solver.log"
    if not audit:
        d.mkdir()
        (d / "probe.smv").write_bytes(raw)
        (d / "byjob.ord").write_bytes(order)
        dump(d / "call.json", {"cmd": cmd, **run_process(cmd, d, log, limit=limit)})
    require(
        (d / "probe.smv").read_bytes() == raw
        and (d / "byjob.ord").read_bytes() == order,
        "same model",
    )
    rec = read((d / "call.json").read_bytes())
    require(rec.pop("cmd") == cmd and rec["log"] == sha(log.read_bytes()), "evidence")
    rec.update(flags=FLAGS[t], probe=sha(raw), order=sha(order))
    if rec["timeout"]:
        rec.update(unknown="timeout")
    elif rec["exit"]:
        rec.update(unknown="exit")
    else:
        try:
            answers, _ = parse(log.read_text(), {"properties": props})
        except (KeyError, ValueError):
            rec.update(unknown="response")
        else:
            require(answers == expectation(k), (k, t, "mismatch"))
            rec.update(answers=answers)
    return rec


def choices(root, level):
    if level == "pilot":
        return list(FLAGS)
    earlier, count = ("pilot", 3) if level == "medium" else ("medium", 1)
    tags = rank(
        read((root / earlier / "results.json").read_bytes()),
        earlier,
        choices(root, earlier),
    )
    require(tags, "no eligible setting")
    return tags[:count]


def main(root, refs, models, level, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    solver = Path(shutil.which("NuSMV"))
    version = sha(solver.read_bytes())
    require(version == source()["tools"][1], "solver")
    d = root / level
    if not audit:
        d.mkdir()
    strategy = choices(root, level)
    limit = LEVELS[level][1]
    rows = {}
    with ThreadPoolExecutor(8) as pool:
        todo = {
            pool.submit(one, d, refs, models, k, t, limit, audit): k + "_" + t
            for k, t in jobs(level, strategy)
        }
        for done in as_completed(todo):
            name = todo[done]
            v = rows[name] = done.result()
            print(
                name,
                v.get("unknown", "complete"),
                v["elapsed_ms"],
                v["rss_bytes"],
                flush=True,
            )
    require(sha(solver.read_bytes()) == version, "changed solver")
    out = {
        "level": level,
        "limit": limit,
        "solver": version,
        "baseline": BASE,
        "results": rows,
    }
    if not audit:
        dump(d / "results.json", out)
    require(frozen(read((d / "results.json").read_bytes())) == frozen(out), "log")
    rank(out, level, strategy)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        strategy = list(FLAGS)
        for level, n in zip(LEVELS, (3, 1, 1), strict=True):
            strategy = rank(
                read((HERE / (level + ".json")).read_bytes()), level, strategy
            )[:n]
    else:
        main(*map(Path, sys.argv[1:4]), sys.argv[4], "--audit" in sys.argv)
