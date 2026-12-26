"""Measure private helper shapes on unchanged receiver pairs; no model answers fed to verification."""

import gzip
import resource
import shutil
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / n) for n in ("v487", "v467")]
from design487 import (
    PILOT,
    SHAPES,
    TOTAL,
    at,
    encode,
    forecast,
    prepare,
    register,
    sha,
    signature,
    unpack,
)
from measure467 import TOOLS, bits, read, require, run_process

PIN = "f0bd91f79034ee952f23bd124cdda56180067b30d551e3385d36de918f7f6699"
UNIT = 5


def guard():
    data = (V / "v487/registration.json").read_bytes()
    require(sha(data) == PIN and data == encode(register()), "registration")


def batches(g):
    require(g in ("pilot", "rest"), g)
    ids = [i for i in range(TOTAL) if (i in PILOT) == (g == "pilot")]
    return [
        [(i, h) for i in ids[s : s + UNIT] for h in SHAPES]
        for s in range(0, len(ids), UNIT)
    ]


def case(item):
    root, b, i, h = item
    n = 2 + len(SHAPES[h])
    y = prepare(i, h)
    row = [i, h, signature(y)]
    with TemporaryDirectory(dir=root) as wd:
        d = Path(wd)
        for k, v in y.items():
            (d / k).write_bytes(v)
        c = run_process(
            [
                str(b),
                "compile",
                "source.yml",
                "reader.yml",
                "--scenario",
                "settings.json",
                "--no-job-limit",
                "--compare-initial-outcomes",
                "--exact-receipt-outcomes",
                "--output",
                "pair.smv",
            ],
            d,
            d / "compile.log",
        )
        if c["exit"]:
            return row + ["compile", (d / "compile.log").read_text()[-190:]]
        model = (d / "pair.smv").read_bytes()
        meta = (d / "pair.smv.map.json").read_bytes()
        m = read(meta)
        require(
            [j["id"] for j in m["ir"]["jobs"]]
            == ["a", "b", *(f"extra{j}" for j in range(n - 2)), "receive0", "receive1"],
            (i, h, "jobs"),
        )
        require(
            [(o["job"], o["step"], o["name"]) for o in m["objects"]]
            == [(0, 1, "report-a"), (1, 1, "report-b")]
            + [(2 + j, 1, f"extra-{j}") for j in range(n - 2)],
            (i, h, "objects"),
        )
        require(
            sorted((r["job"], r["step"], r["object"]) for r in m["object_receipts"])
            == [
                (n + j, 0, "object_" + str("ab".index(k)))
                for j, k in enumerate(at(i)[5])
            ],
            (i, h, "targets"),
        )
        require(
            [x["code"] for x in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
            (i, h, "coverage"),
        )
        obs = run_process(
            [
                str(b),
                "verify",
                "pair.smv",
                "--answers-only",
                "--job-order",
                "--monolithic",
                "--timeout",
                "180",
                "--log",
                "solver.log",
            ],
            d,
            d / "call.log",
            limit=210,
        )
        if obs["exit"] or obs["timeout"]:
            return row + [
                "timeout"
                if obs["timeout"]
                or b'"status": "timeout"' in (d / "call.log").read_bytes()
                else "exit",
                obs["log"],
                sha(model),
                obs["elapsed_ms"],
                obs["rss_bytes"],
            ]
        data = read((d / "call.log").read_bytes())
        log = (d / "solver.log").read_bytes()
        require(
            data["initial_states_nonempty"]
            is data["ctl_initial_states_nonempty"]
            is data["answers_only"]
            is True
            and not data["witnesses"]
            and data["status"] == "completed-with-unknown-coverage"
            and b"No deadlock state exists" in log,
            (i, h),
        )
        table = {p["expression"]: p["value"] for p in data["properties"]}
        require(sorted(table) == sorted(m["properties"].values()), "expressions")
        code = bits(m, data, 2)
        observed = "".join(
            str(int(not table[m["properties"][x]])) for x in sorted(unpack(code))
        )
        return row + [
            "ok",
            code,
            observed,
            sha(model),
            sha(meta),
            obs["log"],
            sha(log),
            len(table),
            c["elapsed_ms"],
            obs["elapsed_ms"],
            obs["rss_bytes"],
        ]


def validate(doc, expected):
    require(
        doc["tools"] == TOOLS and doc["registration"] == PIN and doc["seconds"] > 0,
        "record",
    )
    counts = Counter()
    issues = []
    codes = {}
    for r, (i, h) in zip(doc["rows"], expected, strict=True):
        require(r[:3] == [i, h, signature(prepare(i, h))], (i, h))
        counts["tested"] += 1
        if r[3] != "ok":
            counts[r[3]] += 1
            issues.append(r)
            continue
        require(
            len(r) == 14
            and all(len(bytes.fromhex(x)) == 32 for x in r[6:10])
            and r[10] >= 67
            and min(r[11:]) > 0,
            (i, h),
        )
        if i not in codes:
            code = forecast(i)
            exp = unpack(code)
            codes[i] = [code, "".join(str(int(not exp[x])) for x in sorted(exp))]
        code, q = codes[i]
        require(
            len(r[4]) == 39 and len(r[5]) == 67 and set(r[4] + r[5]) <= set("01"),
            (i, h),
        )
        diff = sum(a != b for a, b in zip(r[5], q, strict=True))
        counts.update(verified=1, queries=r[10], different=diff)
        if diff or code != r[4]:
            issues.append([i, h, code, r[4], q, r[5]])
    return counts, issues


def load(path):
    return read(gzip.decompress(path.read_bytes()))


def save(path, doc):
    temp = path.with_name(path.name + ".new")
    with temp.open("xb") as f:
        f.write(gzip.compress(encode(doc), mtime=0))
    path.hardlink_to(temp)


def verify(stage, groups):
    allrows = []
    counts = Counter()
    errors = []
    for j, batch in enumerate(groups):
        info = load(stage / f"{j:03d}.json.gz")
        c, e = validate(info, batch)
        counts.update(c)
        errors.extend(e)
        allrows.extend(info["rows"])
    return counts, errors, allrows


def run(work, b, g, n, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    guard()

    def tools():
        return [sha(t.read_bytes()) for t in (b, Path(shutil.which("NuSMV")))]

    require(tools() == TOOLS and 0 < n <= 20, "tools")
    if g == "rest":
        c, e, _ = verify(work / "pilot", batches("pilot"))
        require(not e and c["verified"] == 495, "pilot")
    groups = batches(g)
    folder = work / g
    if not audit:
        folder.mkdir(exist_ok=True)
    start = time.monotonic()
    totals = Counter()
    with ProcessPoolExecutor(n) as pool:
        for j, batch in enumerate(groups):
            path = folder / f"{j:03d}.json.gz"
            if not audit and not path.exists():
                s = time.monotonic()
                rows = list(pool.map(case, ((folder, b, i, h) for i, h in batch)))
                save(
                    path,
                    {
                        "tools": tools(),
                        "registration": PIN,
                        "rows": rows,
                        "seconds": round(time.monotonic() - s, 2),
                    },
                )
            c, e = validate(load(path), batch)
            totals.update(c)
            if not audit and (j % 12 == 0 or g == "pilot" or e):
                print(
                    g,
                    j,
                    dict(totals),
                    round(time.monotonic() - start, 1),
                    e[:2],
                    flush=True,
                )
            require(not e, (j, e[:1]))
    c, e, rows = verify(folder, groups)
    require(c == totals and not e and tools() == TOOLS, "totals")
    consolidated = work / (g + ".json.gz")
    doc = {"tools": TOOLS, "registration": PIN, "counts": dict(c), "rows": rows}
    if not audit and not consolidated.exists():
        save(consolidated, doc)
    require(load(consolidated) == doc, "consolidation")
    print(g, dict(totals), round(time.monotonic() - start, 1), flush=True)


if __name__ == "__main__":
    work, b, g, n, *flags = sys.argv[1:]
    require(flags in ([], ["--audit"]), "flags")
    run(Path(work), Path(b).resolve(), g, int(n), bool(flags))
