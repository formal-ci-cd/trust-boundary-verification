"""Two AG properties, no manual simplification of the generated model or permission guards."""

import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v316"))
from scale316 import (
    PIN,
    dump,
    files,
    frozen,
    order,
    parse,
    read,
    registry,
    require,
    run,
    run_process,
    sha,
)

TOOLS = [
    "514032ee722d6b6f761d6ef15a9b40d3dfdf2a927c4a7a7f48fd18900eef7611",
    "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f",
]
MODES = {"ordinary": [], "ag": ["-AG"]}
LEVELS = ("pilot", "middle", "large")
PROPS = {
    "no_pr_object_restored": "AG !pr_object_restored",
    "no_pr_artifact_boundary": "AG !pr_artifact_boundary",
}


def selected():
    src = registry()
    require(sha(frozen(src)) == PIN, "prior samples")
    for k, item in src.items():
        orig = files(*item["args"])
        require(
            {n: sha(blob) for n, blob in orig.items()} == item["hashes"], "fixed source"
        )
        cfg = read(orig["settings.json"])
        del cfg["denied_artifact_route"]
        del cfg["classify_completions"]
        cfg["trace_pr_placement"] = "boundary"
        base = orig["reader.yml"]
        require(base.count(b"contents: write") == 1, "permission")
        group = (
            "pilot"
            if k == "10-chain-K"
            else "large"
            if item["args"][0] >= 40
            else "middle"
        )
        for perm in ("read", "write"):
            y = {
                **orig,
                "settings.json": frozen(cfg),
                "reader.yml": base.replace(
                    b"contents: write", b"contents: " + perm.encode()
                ),
            }
            yield (
                k + "-" + perm,
                group,
                y,
                {
                    "no_pr_object_restored": True,
                    "no_pr_artifact_boundary": perm == "write",
                },
            )


def registration():
    return {k: [g, {n: sha(v) for n, v in y.items()}, w] for k, g, y, w in selected()}


def prepare(d, b, y, k, audit):
    cmd = [
        str(b),
        "compile",
        "source.yml",
        "reader.yml",
        "--scenario",
        "settings.json",
        "--no-job-limit",
        "--output",
        "pair.smv",
    ]
    if not audit:
        d.mkdir()
        for name, blob in y.items():
            (d / name).write_bytes(blob)
        dump(d / "build.json", run(cmd, d, "build"))
    rec = read((d / "build.json").read_bytes())
    require(
        rec["cmd"] == cmd
        and rec["code"] == 0
        and all((d / n).read_bytes() == v for n, v in y.items()),
        "input",
    )
    raw = (d / "pair.smv").read_bytes()
    meta = (d / "pair.smv.map.json").read_bytes()
    m = read(meta)
    jobs = m["ir"]["jobs"]
    sender = int(k.split("-")[0])
    require(
        len(jobs) == sender + 1
        and all(j["run"] == 0 for j in jobs[:-1])
        and m["ir"]["workflows"][0]["permissions"] == {"contents": "read"}
        and all(j["permissions"] is None for j in jobs[:-1])
        and jobs[-1]["run"] == 1
        and jobs[-1]["permissions"]["contents"] == k.split("-")[-1]
        and len(m["object_receipts"]) == 4
        and all(v["job"] == sender for v in m["object_receipts"]),
        "links",
    )
    core, sep, tail = raw.partition(b"CTLSPEC NAME ")
    require(
        sep
        and all(l.startswith(sep) for l in (sep + tail).splitlines())
        and m["primary_property"] == "no_pr_artifact_boundary",
        "body",
    )
    require(
        all(
            m["properties"][n] == v
            and raw.count(f"CTLSPEC NAME {n} := {v};\n".encode()) == 1
            for n, v in PROPS.items()
        ),
        "properties",
    )
    require(
        [v["code"] for v in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        "coverage",
    )
    probe = (
        core
        + b"CTLSPEC FALSE;\n"
        + b"".join(f"CTLSPEC {v};\n".encode() for v in PROPS.values())
    )
    if not audit:
        (d / "probe.smv").write_bytes(probe)
    require((d / "probe.smv").read_bytes() == probe, "source")
    order(d, m, audit, False)
    return {
        "model": sha(raw),
        "map": sha(meta),
        "probe": sha(probe),
        "order": sha((d / "byjob.ord").read_bytes()),
    }


def solve(d, method, want, audit):
    args = [
        "NuSMV",
        "-ctt",
        "-dcx",
        "-i",
        "byjob.ord",
        "-mono",
        *MODES[method],
        "probe.smv",
    ]
    log = d / (method + ".log")
    p = d / (method + ".json")
    if not audit:
        dump(p, {"args": args, **run_process(args, d, log, limit=43200)})
    r = read(p.read_bytes())
    require(r.pop("args") == args and r["log"] == sha(log.read_bytes()), "log")
    if r["timeout"] or r["exit"]:
        r["unknown"] = "timeout" if r["timeout"] else "exit"
    else:
        answers, _ = parse(log.read_text(), {"properties": PROPS})
        require(answers == want, (method, answers, want))
        r["answers"] = answers
    return r


def check(out, group):
    require(
        out["tools"] == TOOLS
        and out["registration"] == sha(frozen(registration()))
        and group in LEVELS,
        "registration",
    )
    rows = out["rows"]
    sample = {k: w for k, g, y, w in selected() if g == group}
    require(rows.keys() == sample.keys(), "group")
    counts = Counter()
    for key, r in rows.items():
        require(
            all(
                len(bytes.fromhex(r[n])) == 32
                for n in ("model", "map", "order", "probe")
            ),
            "fingerprints",
        )
        for m in MODES:
            run = r[m]
            if "answers" in run:
                require(
                    run["answers"] == sample[key]
                    and not run["timeout"]
                    and run["exit"] == 0,
                    "answers",
                )
                counts[m] += 1
            else:
                require(
                    group != "pilot" and (run["timeout"] or run["exit"]), "incomplete"
                )
                counts[m + "-" + run["unknown"]] += 1
    print(group, dict(counts), flush=True)


def main(root, b, group, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def tools():
        return [sha(p.read_bytes()) for p in (b, Path(shutil.which("NuSMV")))]

    require(
        tools() == TOOLS and read((D / "expected.json").read_bytes()) == registration(),
        "pin",
    )
    for prev in LEVELS[: LEVELS.index(group)]:
        check(read((root / prev / "results.json").read_bytes()), prev)
    d = root / group
    if not audit:
        d.mkdir()
    rows = {}
    tasks = {}
    with ThreadPoolExecutor(8) as pool:
        for k, g, y, w in selected():
            if g != group:
                continue
            rows[k] = prepare(d / k, b, y, k, audit)
            for method in MODES:
                tasks[pool.submit(solve, d / k, method, w, audit)] = (k, method)
        for task in as_completed(tasks):
            k, m = tasks[task]
            val = rows[k][m] = task.result()
            print(k, m, val.get("unknown", "ok"), val["elapsed_ms"], flush=True)
    out = {"tools": tools(), "registration": sha(frozen(registration())), "rows": rows}
    if not audit:
        dump(d / "results.json", out)
    require(out == read((d / "results.json").read_bytes()), "replay")
    check(out, group)


if __name__ == "__main__":
    if sys.argv[1:] == ["--register"]:
        print(frozen(registration()).decode(), end="")
    elif len(sys.argv) == 1:
        require(
            read((D / "expected.json").read_bytes()) == registration(), "registration"
        )
        for group in LEVELS:
            check(read((D / (group + ".json")).read_bytes()), group)
    else:
        main(
            Path(sys.argv[1]),
            Path(sys.argv[2]).resolve(),
            sys.argv[3],
            "--audit" in sys.argv,
        )
