"""Matched job layouts across the four-producer DAG panel. SAT-confirm the new primary witnesses."""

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
sys.path[:0] = [str(V / v) for v in ("v470", "v473", "v494", "v468", "v471")]
import inputs468 as a
import inputs471 as b
from archive470 import measured as baseline
from archive473 import measured as alternative
from measure467 import bits
from trial494 import (
    TOOLS as BEFORE,
)
from trial494 import (
    encode,
    normalize,
    pins,
    read,
    replay,
    require,
    run_process,
    sha,
)

TOOLS = [(V / "v513/compiler.sha256").read_text().strip(), BEFORE[1]]
Q = "no_pr_artifact_boundary"


def inventory():
    ref1, h1, _ = baseline()
    ref2, h2, _ = alternative()
    pilot = {a.at(i)[0] for i in a.PILOT_IDS}
    for j, dag in enumerate(a.DAGS):
        g = "pilot" if dag in pilot else "rest"
        for mode in ("NRNR", "RRRR"):
            for p in ("free", "fixed"):
                group = p == "free"
                i = a.index(
                    dag, mode, "1", "0" if group else "1", "1" if group else "0", "SFrw"
                )
                if group:
                    y = a.inputs(*a.at(i))
                    ref = ref1[i]
                    h = h1[i]
                else:
                    args = (i, "SFwr", "1")
                    other = b.index(*args)
                    y = b.inputs(*args)
                    ref = ref2[other]
                    h = h2[other]
                first = "job" if (j + (mode == "NRNR") + group) % 2 else "dependency"
                key = f"{dag:03x}-{mode}-{p}"
                yield (
                    key,
                    y,
                    [
                        g,
                        h,
                        ref,
                        sha(encode({f: sha(data) for f, data in y.items()})),
                        first,
                    ],
                )


def registration():
    items = {k: s for k, y, s in inventory()}
    require(
        len(items) == 2172 and sum(v[0] == "pilot" for v in items.values()) == 244,
        "panel",
    )
    return items


def cases(g):
    data = read(gzip.decompress((D / "registered.json.gz").read_bytes()))
    require(
        g in ("pilot", "rest")
        and data["tools"] == TOOLS
        and data["plan"] == sha((D / "plan.md").read_bytes()),
        g,
    )
    return {k: item for k, item in data["items"].items() if item[0] == g}


def measure(root, binary, name, y, ref):
    with TemporaryDirectory(dir=root) as wd:
        d = Path(wd)
        for f, v in y.items():
            (d / f).write_bytes(v)
        c = run_process(
            [
                str(binary),
                "compile",
                "source.yml",
                "reader.yml",
                "--scenario",
                "settings.json",
                "--exact-receipt-outcomes",
                "--compare-initial-outcomes",
                "--output",
                "pair.smv",
            ],
            d,
            d / "compile.log",
        )
        require(not c["exit"], name)
        raw = (d / "pair.smv").read_bytes()
        m = read((d / "pair.smv.map.json").read_bytes())
        require(sha(raw) == ref[1], name)
        row = {"model": sha(raw)}
        order = ["job", "dependency"]
        if ref[-1] == "dependency":
            order.reverse()
        for mode in (*order, "ag"):
            prefix = mode if mode != "ag" else "dependency"
            flags = (
                ["--answers-only"]
                if mode != "ag"
                else ["--ag-only", "--ag-pin-actor", "--property", Q]
            )
            path = d / (mode + ".json")
            log = d / (mode + ".log")
            r = run_process(
                [
                    str(binary),
                    "verify",
                    "pair.smv",
                    f"--{prefix}-order",
                    "--monolithic",
                    "--timeout",
                    "180",
                    "--log",
                    log.name,
                    *flags,
                ],
                d,
                path,
                limit=220,
            )
            if r["exit"] or r["timeout"]:
                row["unknown"] = [mode, r]
                return row
            data = read(path.read_bytes())
            text = log.read_text()
            require(
                data["status"] == "completed-with-unknown-coverage"
                and data["initial_states_nonempty"]
                is data["ctl_initial_states_nonempty"]
                is True
                and "No deadlock state exists" in text,
                name,
            )
            [digest] = re.findall(r"(?m)^job_order_sha256: ([a-f0-9]{64})$", text)
            require(
                ("job_order_mode: dependency" in text) == (prefix == "dependency"), name
            )
            cell = row[mode] = {
                "order": digest,
                "elapsed_ms": r["elapsed_ms"],
                "rss_bytes": r["rss_bytes"],
                "log": r["log"],
                "solver": sha(log.read_bytes()),
            }
            if mode != "ag":
                require(data["answers_only"] and not data["witnesses"], name)
                answers = {q["expression"]: q["value"] for q in data["properties"]}
                require(
                    len(answers)
                    == len(data["properties"])
                    == len(m["properties"])
                    == 178
                    and set(answers) == set(m["properties"].values()),
                    name,
                )
                cell.update(values=sha(encode(answers)), profile=bits(m, data, 4))
            else:
                positive = ref[2][2] == "1"
                require(
                    data["properties"]
                    == [{"expression": m["properties"][Q], "value": not positive}]
                    and len(data["witnesses"]) == int(positive)
                    and (data.get("ag_inputs_replayed") is True) == positive,
                    name,
                )
                cell["positive"] = positive
                if positive:
                    [w] = data["witnesses"]
                    require(
                        w["property"] == m["properties"][Q]
                        and w["states"][-1]["values"]["pr_artifact_boundary"] == "TRUE",
                        name,
                    )
                    xs, us, loop = normalize(w["states"], m)
                    n = pins(m, xs, us)
                    require(
                        not loop
                        and re.findall(
                            r"(?m)^ag_actor_pins: witness=0 bound=(\d+) steps=(\d+)$",
                            text,
                        )
                        == [(str(n), str(len(us)))],
                        name,
                    )
                    with TemporaryDirectory(dir=d) as tmp:
                        dest = Path(tmp)
                        (dest / "pair.smv").write_bytes(raw)
                        cert = replay(dest, xs, us, False)
                    cell["path"] = [len(us), n, *cert[:2]]
        return row


def audit(g, doc):
    planned = cases(g)
    require(doc["tools"] == TOOLS and doc["rows"].keys() == planned.keys(), g)
    totals = Counter()
    ratios = {"same": [], "reordered": []}
    for k, r in doc["rows"].items():
        _, h, want, _, _ = planned[k]
        require(h == r["model"], k)
        if "unknown" in r:
            totals["unknown"] += 1
            continue
        old, new, path = (r[tag] for tag in ("job", "dependency", "ag"))
        require(
            old["values"] == new["values"] and old["profile"] == new["profile"] == want,
            k,
        )
        require(
            new["order"] == path["order"]
            and path["positive"] == (want[2] == "1") == ("path" in path),
            k,
        )
        group = "same" if old["order"] == new["order"] else "reordered"
        ratios[group].append(new["elapsed_ms"] / old["elapsed_ms"])
        totals.update(pairs=1, answers=178)
        if "path" in path:
            length, n, seed, log = path["path"]
            require(
                0 <= n <= length
                and len(bytes.fromhex(seed)) == len(bytes.fromhex(log)) == 32,
                k,
            )
            totals.update(paths=1, steps=length, pinned=n, unbound=length - n)
    for label, values in ratios.items():
        if values:
            print(label, len(values), median(values), sum(x < 1 for x in values))
    print(g, totals, flush=True)
    return totals


def run(root, binary, g):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def tools():
        return [sha(p.read_bytes()) for p in (binary, Path(shutil.which("NuSMV")))]

    require(tools() == TOOLS, "tools")
    if g == "rest":
        require(
            audit(
                "pilot", read(gzip.decompress((root / "pilot.json.gz").read_bytes()))
            )["pairs"]
            == 244,
            "pilot",
        )
    ref = cases(g)
    selected = {k: (y, item) for k, y, item in inventory() if item[0] == g}
    require({k: t[1] for k, t in selected.items()} == ref, "design")
    with ThreadPoolExecutor(12) as pool:
        results = dict(
            zip(
                selected,
                pool.map(lambda k: measure(root, binary, k, *selected[k]), selected),
                strict=True,
            )
        )
    doc = {"tools": tools(), "rows": results}
    with (root / (g + ".json.gz")).open("xb") as out:
        out.write(gzip.compress(encode(doc), mtime=0))
    audit(g, doc)


if __name__ == "__main__":
    reg = D / "registered.json.gz"
    if sys.argv[1:] == ["--register"]:
        with reg.open("xb") as f:
            f.write(
                gzip.compress(
                    encode(
                        {
                            "tools": TOOLS,
                            "items": registration(),
                            "plan": sha((D / "plan.md").read_bytes()),
                        }
                    ),
                    mtime=0,
                )
            )
    elif len(sys.argv) == 1:
        require(registration() == {**cases("pilot"), **cases("rest")}, "binding")
        for g in ("pilot", "rest"):
            audit(g, read(gzip.decompress((D / (g + ".json.gz")).read_bytes())))
    else:
        root, binary, g = sys.argv[1:]
        run(Path(root), Path(binary).resolve(), g)
