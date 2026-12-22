"""Paired -df trials. Each model and original command is checked before reuse."""

import argparse
import re
import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v189"))
from scaling189 import build, design, need, read, record, sha, trial

PINS = {
    "short": (
        "588c175919b684c1851d77c5e0933625a412e75d15954d0c8facd16798e4b39e",
        [0, 12, 24, 48, 72, 96, 120, 144],
    ),
    "long": (
        "712683a38b78180f5d40d94c7daad26c7343f7af6868165d007875ede7c66f62",
        [168, 192, 216, 240, 252],
    ),
}


def parse_results(r, body, labels):
    answers = re.findall(
        r"^-- specification (.+?)\s+is (true|false)\s*$", body, re.MULTILINE
    )
    status = "timeout" if r["timeout"] else "invalid"
    values = None
    if (
        r["exit"] == 0
        and not r["timeout"]
        and not re.search(
            r"\b(error|aborting|fatal|undefined|unknown command)\b", body, re.IGNORECASE
        )
        and len(answers) == len(labels)
        and {k for k, v in answers} == set(labels)
    ):
        a = dict(answers)
        status = "ok" if a["FALSE"] == "false" else "empty"
        if status == "ok":
            values = [a[k] == "false" for k in labels[1:]]
    return {
        "status": status,
        "answers": values,
        "ms": r["elapsed_ms"],
        "cpu_ms": r["cpu_ms"],
        "rss": r["rss_bytes"],
        "log": r["log"],
    }


def check_one(d, p, k, ref, b, audit):
    token = p / k
    old = read(token / "row.json")
    names, r = build(token, b, ref, audit=True, end=None)
    need(all(old[n] == v for n, v in r.items()) and old["totality"] == "total", "model")
    out = {"probe": old["probe"]}
    wd = d / k
    if not audit:
        wd.mkdir()
    path = token / "all.smv"
    for mode in ["df", "df_coi"] if int(old["model"][1], 16) % 2 else ["df_coi", "df"]:
        cmd = (
            ["NuSMV", "-dynamic", "-dcx", "-df"]
            + (["-coi"] if mode == "df_coi" else [])
            + [str(path.resolve())]
        )
        data = trial(wd, cmd, mode, 900, audit, None)
        out[mode] = parse_results(
            data, (wd / (mode + ".log")).read_text(errors="replace"), names
        )
        if not audit:
            print(k, mode, out[mode]["ms"], out[mode]["status"], flush=True)
    out["initial_ok"] = (
        old.get("initial", old["full"])["status"] == "ok" or out["df"]["status"] == "ok"
    )
    out["mismatch"] = [
        k
        for k in ("df", "df_coi")
        if out[k]["status"] == "ok" and out[k]["answers"] != ref["expected"]
    ]
    record(wd / "row.json", out, audit)
    return out


def main(a):
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    p = a.previous
    pin, sizes = PINS[p.name]
    m = read(p / "metadata.json")
    need(
        m["binary"] == sha(a.binary.resolve())
        and m["solver"] == sha(Path(shutil.which("NuSMV"))),
        "tools",
    )
    plan = read(p / "plan.json")
    need(pin == sha(p / "plan.json") == m["pin"] and plan == design(sizes), "plan")
    need(
        read(p / "results.json") == {k: read(p / k / "row.json") for k in plan}, "rows"
    )
    d = a.dest
    if not a.audit:
        d.mkdir()
    rows = {}
    with ThreadPoolExecutor(a.workers) as pool:
        tasks = {
            pool.submit(check_one, d, p, k, plan[k], a.binary.resolve(), a.audit): k
            for k in sorted(plan, reverse=True)
        }
        for f in as_completed(tasks):
            rows[tasks[f]] = f.result()
    record(d / "results.json", rows, a.audit)
    print(
        len(rows),
        "pairs",
        sum(bool(r["mismatch"]) for r in rows.values()),
        "disagreements",
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for arg in ["previous", "dest", "binary"]:
        ap.add_argument(arg, type=Path)
    ap.add_argument("--workers", type=int, default=10)
    ap.add_argument("--audit", action="store_true")
    main(ap.parse_args())
