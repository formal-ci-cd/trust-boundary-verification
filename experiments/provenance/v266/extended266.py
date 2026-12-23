"""Retry a predeclared subset with the selected order and a longer limit."""

import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v263"))
from order263 import PIN, case, design, dump, encode, order, read, require, score, sha


def subset():
    return {
        key: r
        for key, r in design().items()
        if r["args"][-1] and sum(r["args"][:2]) >= 9 and r["args"][1] >= 2
    }


def main(d, b, end, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    ref = subset()
    require(sha(encode(design())) == PIN and len(ref) == 15, "design")
    if not audit:
        d.mkdir()

    def tools():
        return {
            "binary": sha(b.read_bytes()),
            "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
        }

    meta = tools()

    def configure(path, m, audit):
        return order(path, m, audit, True), 2400

    rows = {}
    with ThreadPoolExecutor(15) as pool:
        jobs = {
            pool.submit(case, d / k, b, r, end, audit, setup_order=configure): k
            for k, r in ref.items()
        }
        for f in as_completed(jobs):
            key = jobs[f]
            row = rows[key] = f.result()
            row["order"] = sha((d / key / "byjob.ord").read_bytes())
            print(key, row.get("ms"), row.get("unknown", "ok"), flush=True)
    report = {"meta": meta, "pin": PIN, "rows": rows}
    if not audit:
        dump(d / "results.json", report)
    require(
        read((d / "results.json").read_bytes()) == report and meta == tools(), "record"
    )
    score(report, ref)


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]).resolve(),
        int(sys.argv[3]),
        "--audit" in sys.argv,
    )
