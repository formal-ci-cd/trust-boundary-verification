"""Repeat both CLI variants together, with the same binary, cap and frozen model."""

import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v290"))
from single290 import TARGETS, dump, one, read, require, sha

CAP = 1440


def check(out):
    base = read((V / "v276/results.json").read_bytes())
    keys = {
        k for k, v in base["rows"].items() if v["dynamic"].get("unknown") == "timeout"
    }
    require(
        out["solver"] == base["meta"]["solver"]
        and out["limit"] == CAP
        and len(keys) == 8
        and len(out["rows"]) == 32,
        "scope",
    )
    for flag in ["default", "static"]:
        counts = Counter()
        for k in sorted(keys):
            for name, i in TARGETS.items():
                r = out["rows"]["/".join([flag, k, name])]
                require(
                    r["model"] == base["rows"][k]["model"]
                    and r["map"] == out["rows"]["/".join(["static", k, name])]["map"],
                    "input",
                )
                if "unknown" in r:
                    require("reachable" not in r, "unknown")
                    counts["domain" if r["query"] is None else "query"] += 1
                else:
                    require(
                        r["reachable"] == base["rows"][k]["grouped"]["answers"][i], k
                    )
                    counts["finished"] += 1
                    counts["positive"] += r["reachable"]
        print(flag, dict(counts))


def main(d, prior, b, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    base = read((V / "v276/results.json").read_bytes())["rows"]
    keys = [k for k, v in base.items() if v["dynamic"].get("unknown") == "timeout"]
    if not audit:
        d.mkdir()
        for flag in ["default", "static"]:
            (d / flag).mkdir()
    solver = Path(shutil.which("NuSMV"))
    out = {
        "binary": sha(b.read_bytes()),
        "solver": sha(solver.read_bytes()),
        "limit": CAP,
        "rows": {},
    }
    with ThreadPoolExecutor(32) as pool:
        tasks = {
            pool.submit(
                one, d / tag, prior, b, k, base[k], q, audit, tag == "static", CAP
            ): "/".join([tag, k, q])
            for k in keys
            for q in TARGETS
            for tag in ["default", "static"]
        }
        for job in as_completed(tasks):
            key = tasks[job]
            r = out["rows"][key] = job.result()
            print(key, r.get("unknown", r.get("reachable")), flush=True)
    require(
        out["binary"] == sha(b.read_bytes())
        and out["solver"] == sha(solver.read_bytes()),
        "tools",
    )
    if not audit:
        dump(d / "results.json", out)
    require(read((d / "results.json").read_bytes()) == out, "record")
    check(out)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        check(read(Path(__file__).with_name("results.json").read_bytes()))
    else:
        main(*(Path(v).resolve() for v in sys.argv[1:4]), "--audit" in sys.argv)
