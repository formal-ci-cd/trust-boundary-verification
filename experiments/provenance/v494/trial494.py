"""Paired replay audit on previously observed small models. Distinguish formula, state and input equality."""

import gzip
import re
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / x) for x in ("v483", "v427")]
import trial483 as panel
from inputs481 import at, encode, key
from measure467 import OBS
from replay427 import normalize, read, replay, require, run_process, sha

TOOLS = [(D / "compiler.sha256").read_text().strip(), panel.TOOLS[1]]


def pins(m, xs, us):
    counters = [f"pc_j{j}" for j in range(len(m["ir"]["jobs"]))]
    found = 0
    for a, b, u in zip(xs[:-1], xs[1:], us, strict=True):
        changed = [str(i + 1) for i, n in enumerate(counters) if a[n] != b[n]]
        if len(changed) == 1:
            require(u["actor"] == changed[0], (u["actor"], changed))
            found += 1
    return found


def verify(d, b, m, mode, expected, limit):
    args = [
        str(b),
        "verify",
        "pair.smv",
        "--ag-only",
        "--job-order",
        "--monolithic",
        "--timeout",
        str(limit),
        "--log",
        mode + ".log",
    ]
    if mode == "pin":
        args += ["--ag-pin-actor"]
    args += [x for n in expected for x in ("--property", n)]
    out = d / (mode + ".json")
    obs = run_process(args, d, out, limit=limit + 90)
    solver = (d / (mode + ".log")).read_bytes()
    obs["solver"] = sha(solver)
    if obs["timeout"] or obs["exit"]:
        obs["unknown"] = (
            "timeout"
            if obs["timeout"] or b'"status": "timeout"' in out.read_bytes()
            else "exit"
        )
        return obs
    doc = read(out.read_bytes())
    require(
        doc["status"] == "completed-with-unknown-coverage"
        and doc["initial_states_nonempty"] is doc["ctl_initial_states_nonempty"] is True
        and b"No deadlock state exists" in solver,
        mode,
    )
    props = {n: m["properties"][n] for n in expected}
    answers = {r["expression"]: r["value"] for r in doc["properties"]}
    require(
        doc["selected_properties"] == props
        and len(answers) == len(expected) == len(doc["properties"])
        and all(
            answers[props[n]] is not_reachable for n, not_reachable in expected.items()
        ),
        "answers",
    )
    must = {e: n for n, e in props.items() if not expected[n]}
    require(
        len(must) == len(doc["witnesses"])
        and bool(must) == (doc.get("ag_inputs_replayed") is True),
        "path count",
    )
    actual = {}
    lines = []
    for i, w in enumerate(doc["witnesses"]):
        name = must[w["property"]]
        require(
            name not in actual
            and w["states"][-1]["values"][props[name].removeprefix("AG !")] == "TRUE",
            name,
        )
        xs, us, loops = normalize(w["states"], m)
        bound = pins(m, xs, us)
        require(not loops, name)
        if mode == "pin":
            lines.append((str(i), str(bound), str(len(us))))
        with TemporaryDirectory(dir=d) as tmp:
            folder = Path(tmp)
            shutil.copyfile(d / "pair.smv", folder / "pair.smv")
            fixed, cert, *_ = replay(folder, xs, us, False)
        actual[name] = [len(us), bound, sha(encode(xs)), sha(encode(us)), fixed, cert]
    require(
        re.findall(
            r"(?m)^ag_actor_pins: witness=(\d+) bound=(\d+) steps=(\d+)$",
            solver.decode(),
        )
        == lines,
        "binding log",
    )
    obs.update(paths=actual, answers=answers)
    return obs


def cases(g):
    reg = panel.registered()
    doc = panel.load(panel.D / f"{g}.json.gz")
    require(not panel.score(g, doc, reg), g)
    return {key(*at(i)): doc["rows"][key(*at(i))] for i in panel.subset(g)}


def compute(item):
    root, b, src, j, k, ref = item
    with TemporaryDirectory(dir=root) as tmp:
        d = Path(tmp)
        for n, f in [("pair.smv", "model"), ("pair.smv.map.json", "mapping")]:
            data = (src / k / n).read_bytes()
            require(sha(data) == ref[f], k)
            (d / n).write_bytes(data)
        m = read(data)
        expected = {n: ref["answers"][i] == "0" for i, n in enumerate(OBS)}
        order = ["pin", "free"] if j % 2 == 0 else ["free", "pin"]
        results = {opt: verify(d, b, m, opt, expected, 180) for opt in order}
        return k, {
            "model": ref["model"],
            "mapping": ref["mapping"],
            "order": order,
            **results,
        }


def validate(g, doc):
    sources = cases(g)
    require(doc["tools"] == TOOLS and doc["rows"].keys() == sources.keys(), g)
    counts = Counter()
    ratios = []
    for j, (k, old) in enumerate(sources.items()):
        row = doc["rows"][k]
        require(
            all(row[n] == old[n] for n in ("model", "mapping"))
            and row["order"] == (["pin", "free"] if j % 2 == 0 else ["free", "pin"]),
            k,
        )
        a, f = row["pin"], row["free"]
        if "unknown" in a or "unknown" in f:
            counts["unknown"] += 1
            continue
        require(
            a["answers"]
            == f["answers"]
            == {
                "AG !" + n.removeprefix("no_"): (old["answers"][i] == "0")
                for i, n in enumerate(OBS)
            },
            k,
        )
        require(
            a["paths"].keys()
            == f["paths"].keys()
            == {n for i, n in enumerate(OBS) if old["answers"][i] == "1"},
            k,
        )
        ratios.append(a["elapsed_ms"] / f["elapsed_ms"])
        counts.update(settings=1, answers=3)
        for n, x in a["paths"].items():
            y = f["paths"][n]
            for path in [x, y]:
                require(
                    0 <= path[1] <= path[0]
                    and len(path) == 6
                    and all(len(bytes.fromhex(h)) == 32 for h in path[2:]),
                    k,
                )
            counts.update(
                paths=1,
                states_differ=x[2] != y[2],
                inputs_only=x[2] == y[2] and x[3] != y[3],
                fixed_equal=x[4] == y[4],
                steps=x[0],
                pins=x[1],
            )
    print(g, counts, median(ratios) if ratios else None, flush=True)
    return counts


def main(root, b, src, g):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def tools():
        return [sha(t.read_bytes()) for t in (b, Path(shutil.which("NuSMV")))]

    require(tools() == TOOLS, "tools")
    if g == "rest":
        require(
            validate("pilot", panel.load(root / "pilot.json.gz"))["settings"] == 90,
            "pilot",
        )
    todo = cases(g)
    with ThreadPoolExecutor(6) as pool:
        rows = dict(
            pool.map(
                compute,
                ((root, b, src / g, j, k, r) for j, (k, r) in enumerate(todo.items())),
            )
        )
    doc = {"tools": tools(), "rows": rows}
    path = root / (g + ".json.gz")
    with path.open("xb") as out:
        out.write(gzip.compress(encode(doc), mtime=0))
    require(doc == panel.load(path), "archive")
    validate(g, doc)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        print(
            sum(
                (
                    validate(g, panel.load(D / (g + ".json.gz")))
                    for g in ("pilot", "rest")
                ),
                Counter(),
            )
        )
    else:
        root, b, src, g = sys.argv[1:]
        main(Path(root), Path(b).resolve(), Path(src), g)
