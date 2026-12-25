"""Run the ordinary verification CLI and the job-grouped single relation on the same source."""

import gzip
import re
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v353"))
from public353 import (
    FIRST,
    SOLVER,
    digest,
    dump,
    encode,
    position_counts,
    read,
    require,
    run,
    summary,
    trial,
)
from public353 import (
    cases as old_cases,
)


def cases():
    # The parallel child skip order was constrained after v353. Pin that measured baseline.
    raw = (D.parent / "v374/results.json.gz").read_bytes()
    require(
        digest(raw)
        == "5ff16e8d894c8a07a252fb712270d624dc1c95f88d51f9a24f11f328b100a051",
        "parallel archive",
    )
    later = read(gzip.decompress(raw))["rows"]
    ref = old_cases()
    for k, (y, r, model, mapping) in ref.items():
        if "-" not in k:
            continue
        key = k + "-" + "B" * len(k.split("-")[0])
        _, new, meta, *_ = later[key]
        require(model != new and meta == mapping, "parallel baseline")
        ref[k] = y, r, new, meta
    return ref


def one(d, b, k, data, audit):
    base = trial(d, b, k, data, audit)
    prev = read((d / "report.log").read_bytes())
    args = [
        str(b),
        "verify",
        "pair.smv",
        "--job-order",
        "--monolithic",
        "--timeout",
        "300",
        "--log",
        "layout.log",
    ]
    if not audit:
        dump(d / "layout-call.json", run(args, d, "candidate"))
    obs = read((d / "layout-call.json").read_bytes())
    require(obs["cmd"] == args and obs["code"] == 0, (k, "invoke", obs["code"]))
    info = read((d / "candidate.log").read_bytes())
    log = (d / "layout.log").read_bytes()
    require(
        b" -mono -ctt " in log
        and b"No deadlock state exists" in log
        and b" -i " in log,
        "flags",
    )
    [order] = re.findall(rb"(?m)^job_order_sha256: ([a-f0-9]{64})$", log)
    ids = (
        "initial_states_nonempty",
        "ctl_initial_states_nonempty",
        "completions",
        "properties",
        "status",
        "exit_code",
    )
    require(all(prev[n] == info[n] for n in ids), "summary")
    negative = Counter(p["expression"] for p in prev["properties"] if not p["value"])
    for report in (info, prev):
        require(
            Counter(x["property"] for x in report["witnesses"]) == negative,
            "witness coverage",
        )
    m = read((d / "pair.smv.map.json").read_bytes())
    y = data[0]
    counts = position_counts(info, d, m, y) if "-" in k else {}
    return {
        "old": base,
        "new": [*base[:2], digest(log), base[3], counts],
        "order": order.decode(),
        "properties": len(prev["properties"]),
        "answers": digest(encode(info["properties"])),
        "negative": sum(negative.values()),
        "traces_match": prev["witnesses"] == info["witnesses"],
        "times": [prev["seconds"], info["seconds"]],
    }


def check(out, which):
    totals = Counter()
    ref = cases()
    for side in ("old", "new"):
        summary(
            {**out, "rows": {k: v[side] for k, v in out["rows"].items()}},
            which,
            ref=ref,
        )
    for k, v in out["rows"].items():
        require(
            all(len(bytes.fromhex(v[f])) == 32 for f in ("order", "answers"))
            and v["properties"] >= 29
            and 0 < v["negative"] <= v["properties"]
            and len(v["times"]) == 2
            and min(v["times"]) > 0,
            k,
        )
        totals.update(
            properties=v["properties"],
            negative=v["negative"],
            different_traces=int(not v["traces_match"]),
        )
    print(which, dict(totals), flush=True)
    for label, records in (
        ("all", list(out["rows"].values())),
        ("separate", [v for v in out["rows"].values() if not v["old"][4]]),
        ("parallel", [v for v in out["rows"].values() if v["old"][4]]),
    ):
        if not records:
            continue
        print(
            label,
            len(records),
            [round(median(v["times"][i] for v in records), 3) for i in (0, 1)],
            round(median(v["times"][0] / v["times"][1] for v in records), 3),
            sum(v["times"][0] < v["times"][1] for v in records),
        )


def main(root, b, which, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def tools():
        return [digest(t.read_bytes()) for t in (b, Path(shutil.which("NuSMV")))]

    model = D.parents[2] / "tools/visualizer/model.py"
    out = {"tools": tools(), "view": digest(model.read_bytes())}
    require(out["tools"][1] == SOLVER and which in ("pilot", "rest"), "mode")
    if which == "rest":
        pilot = read((root / "pilot/results.json").read_bytes())
        require(pilot["tools"] == out["tools"], "previous")
        check(pilot, "pilot")
    d = root / which
    if not audit:
        d.mkdir()
    ref = cases()
    with ThreadPoolExecutor(5) as pool:
        batch = {
            k: pool.submit(one, d / k, b, k, y, audit)
            for k, y in sorted(ref.items())
            if (k in FIRST) == (which == "pilot")
        }
        out["rows"] = {k: t.result() for k, t in batch.items()}
    require(out["tools"] == tools(), "binary")
    if not audit:
        dump(d / "results.json", out)
    require(read((d / "results.json").read_bytes()) == out, "saved")
    check(out, which)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        a, b = [read((D / (n + ".json")).read_bytes()) for n in ("pilot", "rest")]
        require(
            a["tools"]
            == b["tools"]
            == [
                "9ced2f7a1c6b86d36dfdf226d0d4c7184208c287797d3787fdfffeeefcfbcc5f",
                SOLVER,
            ]
            and a["view"] == b["view"]
            and a["rows"].keys() == FIRST
            and not a["rows"].keys() & b["rows"].keys(),
            "pool",
        )
        check({**a, "rows": {**a["rows"], **b["rows"]}}, "all")
    else:
        main(
            Path(sys.argv[1]).resolve(),
            Path(sys.argv[2]).resolve(),
            sys.argv[3],
            "--audit" in sys.argv,
        )
