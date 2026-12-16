"""Two closed runs with a shared control environment; ask NuSMV about joint states only."""

import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from long_order import check, read, sha

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v4"))
from probe import decode

PIN = "dc9334e9d6954e85d19e037c18ae7d945cae5cabe9fb4a97b7aa99dea3071542"


def run_process(cmd, wd, log, req=None, limit=None):
    start = time.monotonic()
    with (
        log.open("xb") as output,
        (req or Path(os.devnull)).open("rb") as inp,
        subprocess.Popen(cmd, cwd=wd, stdin=inp, stdout=output, stderr=subprocess.STDOUT) as p,
    ):
        timed = False
        while True:
            pid, status, stats = os.wait4(p.pid, os.WNOHANG)
            if pid:
                break
            if limit and time.monotonic() - start > limit:
                timed = True
                p.kill()
                _, status, stats = os.wait4(p.pid, 0)
                break
            time.sleep(0.004)
        p.returncode = os.waitstatus_to_exitcode(status)
    return {
        "exit": p.returncode,
        "timeout": timed,
        "rss_bytes": stats.ru_maxrss * (1 if sys.platform == "darwin" else 1024),
        "elapsed_ms": round((time.monotonic() - start) * 1000, 2),
        "cpu_ms": round(1000 * (stats.ru_stime + stats.ru_utime), 2),
        "log": sha(log),
    }


def product_side(text, label, terms):
    header, rest = text.split("\nFROZENVAR\n")
    shared, body = rest.split("\nVAR\n")
    const = header.split("CONSTANTS ")[1].strip()[:-1].split(", ")
    args = re.findall(r"^  (\w+) : ", shared, re.MULTILINE)
    check(
        len(set(args)) == len(args) == len(shared.splitlines()) - 1
        and shared.splitlines().count("IVAR") == 1,
        "shared input",
    )
    code, props = body.split("\nCTLSPEC ", 1)
    check(all(x.startswith("CTLSPEC ") for x in ("CTLSPEC " + props).splitlines()), "truncated")
    vars_, logic = code.split("\nDEFINE\n", 1)
    states = re.findall(r"^  (\w+) : ", vars_, re.MULTILINE)
    init = re.findall(r"^  init\((\w+)\)", logic, re.MULTILINE)
    nxt = re.findall(r"^  next\((\w+)\)", logic, re.MULTILINE)
    check(
        sorted(states) == sorted(init) == sorted(nxt)
        and len(set(states)) == len(vars_.splitlines()),
        "free state",
    )
    check("{" not in re.sub(r" in \{[\w, ]+\}", "", logic) and "union" not in logic, "free value")
    params = ", ".join(args)
    module = (
        "MODULE "
        + label
        + "("
        + params
        + ")\nVAR\n"
        + code
        + "\nDEFINE\n"
        + "".join("  pair_" + k + " := " + v + ";\n" for k, v in terms.items())
    )
    return const, shared, params, module


def build(binary, d, files, word, cut, label):
    d.mkdir()
    for f, text in files.items():
        check(f in ("scenario.json", "0.yml", "1.yml"), "input")
        (d / f).write_text(text)
    cmd = [
        binary,
        "compile",
        *sorted(x for x in files if x.endswith(".yml")),
        "--scenario",
        "scenario.json",
        "--trace-lineage",
        "object_0:item.txt",
        "--trace-write-scope",
        "contents",
        "--output",
        "model.smv",
    ]
    record = run_process(cmd, d, d / "compile.log")
    check(record["exit"] == 0, "compiler")
    m = read(d / "model.smv.map.json")
    jobs = m["ir"]["jobs"]
    idx = {j["id"]: i for i, j in enumerate(jobs)}
    n = len(word)
    check(len(jobs) == len(idx) == n + 1 and len(m["objects"]) == n, "cardinality")
    end = idx["task" + str(n)]
    [site] = [x for x in m["use_sites"] if x["job"] == end and x["kind"] == "file-read"]
    clauses = [site["content_flag"]]
    for i in range(n + 1):
        j = idx["task" + str(i)]
        check(jobs[j]["run"] == int(bool(cut and i >= cut)), "boundary")
        clauses.extend([f"pc_j{j} = done", f"!cancelled_j{j}"])
        if i == n:
            break
        [o] = [x for x in m["objects"] if x["job"] == j and x["name"] == "piece-" + str(i)]
        check(o["cache"] == (word[i] == "C"), "medium")
        [r] = [
            x
            for x in m["member_receipts"]
            if x["object"] == o["id"]
            and x["job"] == idx["task" + str(i + 1)]
            and x["destination"] == "/workspace/store/item.txt"
            and x["step"] == 0
        ]
        clauses.extend([o["id"], r["received"]])
    var = f"file_j{end}_v" + b"/workspace/decision".hex()
    check(var + "_content" in m["variables"], "no output")
    clauses.append(var)
    terms = {
        "complete": " & ".join(clauses),
        "linked": m["lineage"]["reads"][site["symbol"]],
        "right": m["lineage"]["rights"][str(end)]["contents"],
    }
    for v in ["amber", "blue", "fixed"]:
        val = "v" + (v + "\n").encode().hex()
        terms[v] = (
            var + "_content = " + val
            if val in m["variables"][var + "_content"]["domain"]
            else "FALSE"
        )
    record.update(
        model=sha(d / "model.smv"),
        mapping=sha(d / "model.smv.map.json"),
        diagnostics=sorted({x["code"] for x in m["ir"]["diagnostics"]}),
    )
    return product_side((d / "model.smv").read_text(), label, terms), record


def together(a, b, output):
    l, x, arg, one = a
    r, y, arg2, two = b
    check(x == y and arg == arg2, "not shared")
    model = (
        "MODULE main\nCONSTANTS "
        + ", ".join(sorted(set(l + r)))
        + ";\nFROZENVAR\n"
        + x
        + "\nVAR\n  a : left("
        + arg
        + ");\n  b : right("
        + arg
        + ");\nDEFINE\n"
    )

    def both(t):
        return "(a.pair_" + t + " & b.pair_" + t + ")"

    equal = "(" + " | ".join(both(t) for t in ["amber", "blue", "fixed"]) + ")"
    op = "(a.pair_" + output[0] + " & b.pair_" + output[1] + ")"
    q = {
        "complete": both("complete"),
        "linked": "test_complete & " + both("linked"),
        "unlinked": "test_complete & !" + both("linked"),
        "changed": "test_complete & !" + equal,
        "same": "test_complete & " + equal,
        "granted": "test_complete & " + both("right"),
        "write_link": "test_linked & " + both("right"),
        "write_change": "test_changed & " + both("right"),
        "outside": "test_complete & !" + op,
    }
    return model + "".join(f"  test_{name} := {v};\n" for name, v in q.items()) + one + two, list(q)


def request(method, keys, k=48):
    inv = "check_invar" if method == "bdd" else f"check_invar_bmc_inc -a zigzag -k {k}"
    return "\n".join(
        [
            "read_model -i test.smv",
            "go" if method == "bdd" else "go_bmc",
            "echo BEGINV4",
            *[inv + ' -p "' + v + '"' for v in ["FALSE", *["!test_" + n for n in keys]]],
            "echo ENDV4",
            "quit",
            "",
        ]
    ).encode()


def solve(d, method, keys, limit=120):
    req = d / (method + ".in")
    log = d / (method + ".log")
    req.write_bytes(request(method, keys))
    record = run_process(["NuSMV", "-int"], d, log, req, limit)
    record["commands"] = sha(req)
    if record["exit"] or record["timeout"]:
        return record
    try:
        record["answers"] = decode(log.read_bytes(), keys)
    except ValueError as e:
        record["error"] = str(e)
    return record


def examine(binary, root, key, row):
    word, cut, _, _ = key.split("-")
    d = root / key
    d.mkdir()
    result = {"status": "unknown", "key": key}
    try:
        a, result["a"] = build(binary, d / "a", row["a"], word, int(cut), "left")
        b, result["b"] = build(binary, d / "b", row["b"], word, int(cut), "right")
        text, keys = together(a, b, row["output"])
        (d / "test.smv").write_text(text)
        result.update(model=sha(d / "test.smv"), size=len(text))
        for method in ["sat", "bdd"]:
            result[method] = solve(d, method, keys)
        vals = [result[m].get("answers") for m in ("sat", "bdd")]
        if all(vals):
            result["status"] = (
                "solver-difference"
                if vals[0] != vals[1]
                else "vacuous"
                if not vals[0]["complete"]
                else "match"
                if vals[0] == row["expect"]
                else "mismatch"
            )
    except (ValueError, KeyError, IndexError) as e:
        result["error"] = str(e)
    (d / "result.json").write_text(json.dumps(result, indent=2))
    return result


def main(binary, design, d, mode):
    check(sha(design) == PIN, "precommit")
    rows = read(design)
    if mode == "pilot":
        keys = ["A-0", "C-0", "CA-1", "AC-2", "CCC-3", "AAA-2", "CAC-0", "ACA-1"]
        rows = {k + "-forward-write": rows[k + "-forward-write"] for k in keys}
    d.mkdir()
    with ThreadPoolExecutor(4) as pool, (d / "reports.jsonl").open("w") as f:
        for r in pool.map(lambda key: examine(binary, d, key, rows[key]), rows):
            print(json.dumps(r), file=f, flush=True)
            if r["status"] != "match":
                print(r["key"], r["status"], r.get("error", ""), flush=True)
    (d / "pins.json").write_text(
        json.dumps(
            {
                "design": sha(design),
                "binary": sha(binary),
                "solver": sha(Path(shutil.which("NuSMV"))),
                "reports": sha(d / "reports.jsonl"),
            }
        )
    )
    print(Counter(json.loads(l)["status"] for l in (d / "reports.jsonl").read_text().splitlines()))


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4])
