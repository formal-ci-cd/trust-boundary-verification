"""Match Rust/NuSMV observations to the pinned v191 synthetic history table."""

import shutil
import sys
import tempfile
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
from pathlib import Path

from series import dump, frozen, material, plan, require, sha

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v187"))
from evaluate import parse, read, run
from trace165 import decode, step, witness

PIN = "870554a93f7950446886cc5fcd82c716650eaa6e5d497163dec692a2d95645b7"


def bind(m, n):
    jobs = m["ir"]["jobs"]
    require(
        [(j["run"], j["id"]) for j in jobs] == [(0, "build"), (1, "inspect")], "jobs"
    )
    q = m["run_pair"]["artifact_queries"]
    require(len(q["saves"]) == len(q["restored"]) == len(q["writable"]) == n, "width")
    require(len(q["branches"]) == n * (n - 1) // 2, "pairs")
    props = {}
    by = {}

    def register(name, key):
        require(name not in props and key not in props.values(), "alias")
        props[name] = key

    for i in range(n):
        [o] = [
            o
            for o in m["objects"]
            if o["job"] == 0 and o["step"] == n + i and o["name"] == "sample"
        ]
        oid = o["id"]
        [r] = [
            r["received"]
            for r in m["object_receipts"]
            if r["object"] == oid
            and r["job"] == 1
            and r["step"] == 0
            and r["destination"] == "/workspace/inbox"
        ]
        by[i] = (oid, r)
        for tag, table, item in [
            ("save", "saves", oid),
            ("get", "restored", r),
            ("write", "writable", r),
        ]:
            register(f"{tag}{i}", "no_" + q[table][item])
    for i, j in combinations(range(n), 2):
        [pair] = [
            p
            for p in q["branches"]
            if p["earlier_receipt"] == by[i][1] and p["later_receipt"] == by[j][1]
        ]
        register(f"at{i}_{j}", "no_" + pair["checkpoint"])
        register(f"both{i}_{j}", "no_" + pair["together"])
        register(f"pair{i}_{j}", pair["no_branch_property"])
    require(
        set(props.values())
        == {p for p in m["properties"] if p.startswith("no_pr_gen_")},
        "unbound",
    )
    return props, by


def inspect(z, r, cmd, verify):
    files = material(*r["args"])
    require(len(set(z.namelist())) == len(z.namelist()), "duplicate file")
    for name, blob in files.items():
        require(
            sha(z.read(name)) == r["files"][name] and z.read(name) == blob, "inputs"
        )
    rc = read(z.read("rc.json"))
    require(rc["build"]["cmd"] == list(map(str, cmd)), "compiler")
    if rc["build"]["code"] != 0:
        return {"unknown": "compile"}
    require(rc["ctl"]["cmd"] == verify, "solver")
    if rc["ctl"]["code"] != 0:
        return {"unknown": "ctl " + str(rc["ctl"]["code"])}
    require(z.read("query.smv") == z.read("pair.smv") + TAIL, "probe")
    m = read(z.read("pair.smv.map.json"))
    n = len(r["args"][0]) + 1
    all_ans, blocks = parse(z.read("ctl.log").decode(), m)
    props, by = bind(m, n)
    answers = {k: all_ans[s] for k, s in props.items()}
    evidence = {}
    for i, (oid, receipt) in by.items():
        if answers[f"save{i}"]:
            seq, acts = decode(blocks[props[f"save{i}"]])
            point = next(t for t, s in enumerate(seq) if s[oid] == "TRUE")
            require(
                point > 0
                and seq[point]["fork_r0"] == "TRUE"
                and seq[point][oid + "_untrusted"] == "TRUE",
                "save",
            )
            step(seq, acts, point, 0, n + i)
        for tag in ("get", "write"):
            key = f"{tag}{i}"
            if answers[key]:
                ([_, obj, begin, end],) = witness(
                    blocks[props[key]], m, "write" if tag == "write" else "p2"
                )
                require(obj == oid, "generation")
                evidence[key] = [obj, receipt, begin, end]
    return {
        "answers": answers,
        "evidence": evidence,
        "mapping": sha(z.read("pair.smv.map.json")),
        "smv": sha(z.read("pair.smv")),
        "codes": sorted({v["code"] for v in m["ir"]["diagnostics"]}),
    }


TAIL = b"\nTRANS cancel_job = 0\nCTLSPEC FALSE;\n"


def trial(d, b, key, r, audit, *, split=False):
    cmd = [
        b,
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
    if split:
        cmd.append("--split-artifact-overwrite")
    verify = ["NuSMV", "-ctt", "-dynamic", "query.smv"]
    path = d / (key + ".zip")
    if not audit:
        with tempfile.TemporaryDirectory(dir=d) as temp:
            w = Path(temp)
            for name, data in material(*r["args"]).items():
                (w / name).write_bytes(data)
            rc = {"build": run(cmd, w, "build")}
            if rc["build"]["code"] == 0:
                (w / "query.smv").write_bytes((w / "pair.smv").read_bytes() + TAIL)
                rc["ctl"] = run(verify, w, "ctl")
            dump(w / "rc.json", rc)
            with zipfile.ZipFile(
                path, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=2
            ) as z:
                for f in w.iterdir():
                    z.write(f, f.name)
    with zipfile.ZipFile(path) as z:
        try:
            result = inspect(z, r, cmd, verify)
        except (KeyError, ValueError, StopIteration) as e:
            result = {"unknown": "binding or trace " + repr(e)}
    return {"archive": sha(path.read_bytes()), **result}


def count(rows, ref):
    require(rows.keys() == ref.keys(), "sample")
    summary = {}
    for n in [3, 4]:
        c = Counter()
        codes = Counter()
        flips = {}
        unknown = {}
        for k, r in rows.items():
            if len(ref[k]["args"][0]) + 1 != n:
                continue
            c["inputs"] += 1
            if "unknown" in r:
                unknown[k] = r["unknown"]
                continue
            a = r["answers"]
            codes.update(r["codes"])
            exp = ref[k]["expected"]
            require(
                a.keys() == exp.keys() and all(type(x) is bool for x in a.values()),
                "answers",
            )
            if a != exp:
                flips[k] = [p for p in exp if exp[p] != a[p]]
            c["checked"] += 1
            c["matched"] += a == exp
            c["properties"] += len(a)
            c["witnesses"] += len(r["evidence"])
            c["some"] += any(a[f"get{i}"] for i in range(n))
            for i, j in combinations(range(n), 2):
                both = a[f"get{i}"] and a[f"get{j}"]
                branch = a[f"pair{i}_{j}"]
                c["pairs"] += 1
                c["ready"] += a[f"at{i}_{j}"]
                c["separate"] += both
                c["shared"] += branch
                c["together"] += a[f"both{i}_{j}"]
                c["inconsistent"] += branch and not (both and a[f"at{i}_{j}"])
        summary[str(n)] = {
            "counts": c,
            "codes": codes,
            "mismatch": flips,
            "unknown": unknown,
        }
    return summary


def main(d, b, workers, audit):
    ref = plan()
    require(sha(frozen(ref)) == PIN, "precommit")
    if not audit:
        d.mkdir()
    with ThreadPoolExecutor(workers) as pool:
        rows = dict(
            zip(
                ref, pool.map(lambda k: trial(d, b, k, ref[k], audit), ref), strict=True
            )
        )
    results = count(rows, ref)
    out = {
        "binary": sha(b.read_bytes()),
        "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
        "pin": PIN,
        "results": results,
    }
    for k, v in [("rows", rows), ("results", out)]:
        p = d / (k + ".json")
        if not audit:
            dump(p, v)
        require(read(p.read_bytes()) == v, "recount")
    for group, r in results.items():
        print(
            group,
            r["counts"],
            r["codes"],
            len(r["mismatch"]),
            Counter(r["unknown"].values()),
        )


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]).resolve(),
        int(sys.argv[3]),
        "--audit" in sys.argv,
    )
