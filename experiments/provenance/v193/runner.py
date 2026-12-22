"""Exhaust a fixed parameter grid of generated teaching examples. Never run a workflow."""

import argparse
import resource
import shutil
import sys
import tempfile
import time
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from reference import encode, files, registry, report, require, save, sha

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v187"), str(V / "v111")]
from evaluate import parse, read
from totality import named
from trace165 import witness

PIN = "7a6d89e64be5624392db26220ea4af0a25858200af4e99ab51c735fdd82bb896"


def experiment(v, mode, fixed, m, smv):
    n = len(v)
    jobs = m["ir"]["jobs"]
    require(
        [j["id"] for j in jobs] == ["author" + str(i) for i in range(n)] + ["receive"],
        "order",
    )
    require(
        [d["code"] for d in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        "coverage",
    )
    require(m.get("split_artifact_overwrite", False) == (mode == "two"), "phase mode")
    q = m["run_pair"]["artifact_queries"]
    require(len(q["restored"]) == n and not q["branches"], "receipts")
    binding = {}
    flags = []
    for i, kind in enumerate(v):
        [obj] = [o for o in m["objects"] if o["job"] == i and o["step"] == 1]
        [r] = [
            r
            for r in m["object_receipts"]
            if r["object"] == obj["id"] and r["job"] == n and r["step"] == 0
        ]
        binding["no_" + q["restored"][r["received"]]] = (i, obj["id"])
        d = f"artifact_delete_j{i}_s1"
        pending = f"artifact_pending_j{i}_s1"
        require((d in m["variables"]) == (kind in "RK"), "deletion")
        require(
            (pending in m["variables"]) == (mode == "two" and kind in "RK"), "pending"
        )
        if fixed and kind in "RK":
            flags.append("TRANS " + d)
    core, sep, tail = smv.partition("CTLSPEC NAME ")
    require(
        sep and all(x.startswith(sep) for x in (sep + tail).splitlines()), "queries"
    )
    names = ["no_pr_object_restored", "no_pr_object_restored_contents_write", *binding]
    props = {p: m["properties"][p] for p in names}
    probe = (
        core
        + "TRANS cancel_job = 0\n"
        + "".join(x + "\n" for x in flags)
        + "CTLSPEC FALSE;\n"
        + "".join(f"CTLSPEC {e};\n" for e in props.values())
    )
    return probe, props, binding


def inspect(body, m, props, binding):
    ans, blocks = parse(body, {"properties": props})
    require(not ans["no_pr_object_restored_contents_write"], "unexpected write")
    hits = []
    for key, (i, oid) in binding.items():
        if not ans[key]:
            continue
        [hit] = witness(blocks[key], m, "p2")
        require(hit[1] == oid, "generation")
        hits.append(i)
    require(ans["no_pr_object_restored"] == bool(hits), "aggregate")
    return sorted(hits)


def run_case(root, b, k, row, mode, audit, limit):
    ops, gate = k.split("-")
    arc = root / (k + "-" + mode + ".zip")
    cmd = [
        str(b),
        "compile",
        "source.yml",
        "reader.yml",
        "--scenario",
        "settings.json",
        "--trace-run-pair",
        "0:1",
        "--trace-pr-placement",
        "generations",
        "--output",
        "pair.smv",
    ]
    if mode == "two":
        cmd.append("--split-artifact-overwrite")

    def ctl(x):
        return ["NuSMV", "-dynamic", "-ctt", x + ".smv"]

    bits = ["0", "1"] if set(ops) & set("RK") else ["0"]
    if not audit:
        with tempfile.TemporaryDirectory(dir=root) as temp:
            wd = Path(temp)
            for n, data in files(ops, gate).items():
                (wd / n).write_bytes(data)

            def do(args, stem, bound):
                return {
                    "args": args,
                    "bound": bound,
                    **named.run_process(args, wd, wd / (stem + ".log"), limit=bound),
                }

            meta = {"build": do(cmd, "build", 120)}
            if meta["build"]["exit"] == 0:
                m = read((wd / "pair.smv.map.json").read_bytes())
                for bit in bits:
                    text, _, _ = experiment(
                        ops, mode, int(bit), m, (wd / "pair.smv").read_text()
                    )
                    (wd / (bit + ".smv")).write_text(text)
                    meta[bit] = do(ctl(bit), bit, limit)
            save(wd / "calls.json", meta)
            with zipfile.ZipFile(
                arc, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=2
            ) as f:
                for p in wd.iterdir():
                    f.write(p, p.name)
    result = {"archive": sha(arc.read_bytes()), "hits": {}, "unknown": {}, "cost": {}}
    with zipfile.ZipFile(arc) as f:
        for n, h in row["inputs"].items():
            require(sha(f.read(n)) == h, "input")
        meta = read(f.read("calls.json"))

        def valid(stem, args, bound):
            rec = meta[stem]
            require(
                rec["args"] == args
                and rec["bound"] == bound
                and rec["log"] == sha(f.read(stem + ".log")),
                "command or hash",
            )
            result["cost"][stem] = [rec["elapsed_ms"], rec["rss_bytes"]]
            if rec["timeout"] or rec["exit"] != 0:
                result["unknown"][stem] = (
                    "timeout" if rec["timeout"] else "exit " + str(rec["exit"])
                )
                return False
            return True

        if not valid("build", cmd, 120):
            return result
        model = f.read("pair.smv")
        result["smv"] = sha(model)
        m = read(f.read("pair.smv.map.json"))
        for bit in bits:
            text, props, binding = experiment(ops, mode, int(bit), m, model.decode())
            require(text.encode() == f.read(bit + ".smv"), "probe")
            if not valid(bit, ctl(bit), limit):
                continue
            try:
                result["hits"][bit] = inspect(
                    f.read(bit + ".log").decode(), m, props, binding
                )
            except (ValueError, KeyError, StopIteration) as e:
                result["unknown"][bit] = "evidence: " + repr(e)
        if len(bits) == 1 and "0" in result["hits"]:
            result["hits"]["1"] = result["hits"]["0"]
    return result


def summarize(rows, ref):
    require(rows.keys() == ref.keys(), "cases")
    out = {"counts": {}, "unknown": {}, "mismatches": {}}
    observed = {}
    for k, modes in rows.items():
        n = len(k.split("-")[0])
        require(set(modes) == {"one", "two"}, "modes")
        c = out["counts"].setdefault(str(n), Counter())
        c["inputs"] += 1
        expected = ref[k]["expected"]
        actual = {}
        for mode, r in modes.items():
            c["trials"] += len(r["cost"]) - 1
            if r["unknown"]:
                out["unknown"][k + mode] = r["unknown"]
            for bit, hits in r["hits"].items():
                actual[mode + bit] = hits
                if hits != expected[mode + bit]:
                    out["mismatches"][k + mode + bit] = [hits, expected[mode + bit]]
        if actual.keys() == expected.keys():
            c["complete"] += 1
            c["matched"] += actual == expected
            observed[k] = {"expected": actual}
            for bit in ("0", "1"):
                s, t = (set(actual[model + bit]) for model in ["one", "two"])
                c["lost" + bit] += bool(s - t)
                c["more" + bit] += bool(t - s)
                c["p2" + bit] += bool(t) and not s
    if not out["unknown"] and not out["mismatches"] and "NKN-success" in observed:
        require(report(observed) == report(ref), "counts")
    return out


def main(args):
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    data = registry()
    require(sha(encode(data)) == PIN, "plan")
    ref = {k: r for k, r in data.items() if len(k.split("-")[0]) in args.jobs}
    require(ref, "jobs")
    d = args.dest
    if not args.audit:
        d.mkdir()
    b = args.binary.resolve()

    def record(k, x):
        p = d / (k + ".json")
        if not args.audit:
            save(p, x)
        require(read(p.read_bytes()) == x, k)

    record(
        "run",
        {
            "pin": PIN,
            "binary": sha(b.read_bytes()),
            "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
            "limit": args.limit,
            "jobs": args.jobs,
        },
    )

    def measure(k):
        if args.end and not args.audit:
            require(time.time() + args.limit * 4 + 250 < args.end, "stop budget")
        return {
            mode: run_case(d, b, k, ref[k], mode, args.audit, args.limit)
            for mode in ("one", "two")
        }

    rows = {}
    with ThreadPoolExecutor(args.workers) as pool:
        futures = {
            pool.submit(measure, k): k
            for k in sorted(ref, key=lambda k: (-k.count("K") - k.count("R"), k))
        }
        for f in as_completed(futures):
            k = futures[f]
            rows[k] = f.result()
            if not args.audit and (len(rows) <= 2 or len(rows) % 10 == 0):
                print(time.time(), len(rows), k, flush=True)
    report = summarize(rows, ref)
    record("rows", rows)
    record("results", report)
    print(
        report["counts"],
        "unknown",
        len(report["unknown"]),
        "mismatches",
        len(report["mismatches"]),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("dest", type=Path)
    p.add_argument("binary", type=Path)
    p.add_argument("--jobs", nargs="+", type=int, required=True)
    p.add_argument("--limit", type=int, default=120)
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--end", type=int)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
