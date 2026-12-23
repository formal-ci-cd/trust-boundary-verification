"""Repeat only unresolved forward/dynamic CTL runs, checking every shared artifact."""

import resource
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from statistics import median

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v261"))
from solve261 import PIN, case, design, dump, encode, read, require, sha

CAP = 43200


def setup():
    a, c, f, r = [
        read((V / f"v{i}/results.json").read_bytes()) for i in [261, 267, 263, 266]
    ]
    ref = design()
    require(
        sha(encode(ref)) == PIN == a["pin"] == c["pin"] == f["pin"] == r["pin"],
        "design",
    )
    require(a["meta"] == c["meta"] == f["meta"] == r["meta"], "tools")
    fixed = f["groups"]["skip"]
    require(
        ref.keys() == a["rows"].keys() == c["rows"].keys() == fixed.keys(), "coverage"
    )
    controls = {}
    for key in ref:
        x, y = a["rows"][key], c["rows"][key]
        z = fixed[key] if "answers" in fixed[key] else r["rows"][key]
        require(
            z["answers"] == ref[key]["expected"]
            and all(x[t] == y[t] == z[t] for t in ("model", "probe")),
            key,
        )
        if "unknown" in x and "unknown" in y:
            controls[key] = z
    require(len(controls) == 38, "cohort")
    return ref, controls, a["meta"]


def score(result):
    ref, controls, meta = setup()
    require(
        result["pin"] == PIN
        and result["meta"] == meta
        and result["rows"].keys() == controls.keys(),
        "scope",
    )
    ratios = []
    for key, x in result["rows"].items():
        y = controls[key]
        require(
            x["limit"] == CAP and all(x[t] == y[t] for t in ("model", "probe")), key
        )
        if "answers" in x:
            require(
                "unknown" not in x
                and x["answers"] == y["answers"] == ref[key]["expected"],
                key,
            )
            ratios.append(x["ms"] / y["ms"])
        else:
            require(bool(x["unknown"]), key)
    print(
        "paired",
        len(ratios),
        "cohort",
        len(controls),
        "union",
        72 + len(ratios),
        "median ratio",
        median(ratios) if ratios else None,
    )


def main(d, b, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    ref, controls, meta = setup()

    def stamp():
        return {
            "binary": sha(b.read_bytes()),
            "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
        }

    require(meta == stamp(), "hash")
    if not audit:
        d.mkdir()

    def one(key):
        x = case(
            d / key,
            b,
            ref[key],
            int(time.time()) + CAP + 600,
            audit,
            limit_seconds=CAP,
        )
        return x

    rows = {}
    with ThreadPoolExecutor(len(controls)) as pool:
        requests = {pool.submit(one, k): k for k in controls}
        for job in as_completed(requests):
            k = requests[job]
            x = rows[k] = job.result()
            print(k, x.get("ms"), x.get("unknown", "ok"), flush=True)
    require(stamp() == meta, "tools")
    result = {"pin": PIN, "meta": meta, "rows": rows}
    if not audit:
        dump(d / "results.json", result)
    require(result == read((d / "results.json").read_bytes()), "replay")
    score(result)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        score(read(Path(__file__).with_name("results.json").read_bytes()))
    else:
        main(Path(sys.argv[1]), Path(sys.argv[2]).resolve(), "--audit" in sys.argv)
