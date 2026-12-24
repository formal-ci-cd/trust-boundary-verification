"""Paired trials on audited synthetic models. Compute one completion barrier, retain all 29 fixed questions."""

import resource
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v328"))
from test328 import (
    BARRIER,
    PIN,
    dump,
    frozen,
    prepare,
    project,
    queries,
    read,
    registry,
    require,
    run,
    select,
    sha,
)

LIMIT = 43200


def bench(src, d, b, k, r, group, audit):
    base = src / k
    info = prepare(base, b, r, True)
    identities = read((V / "v329/checks.json").read_bytes())["pairs"]
    require([info["model"], info["map"]] == identities[k], k)
    m = read((base / "pair.smv.map.json").read_bytes())
    model = (base / "pair.smv").read_bytes()
    cfg = read((base / "settings.json").read_bytes())
    props = queries(m)
    want = select(r["args"][-1])
    for name in (
        "no_denied_artifact_available",
        "no_denied_artifact_restored_contents_write",
    ):
        props[name] = m["properties"][name]
        want[name] = True
    require(len(props) == len(want) == 29, "selection")
    start = time.monotonic()
    full, reduced, stats = project(m, cfg, model, props)
    ms = round(1000 * (time.monotonic() - start), 3)
    if group == "compact":
        m["variables"][BARRIER] = {"kind": "VAR", "domain": "boolean"}
    probe = reduced if group == "compact" else full
    out = d / k
    result = run(out, probe, props, want, m, LIMIT, audit)
    prep = [
        read((out / (phase + ".json")).read_bytes())["elapsed_ms"]
        for phase in ("old", "new")
    ]
    file = out / "row.json"
    if audit:
        ms = read(file.read_bytes())["projection_ms"]
    row = {
        "result": result,
        "projection_ms": ms,
        "order_check_ms": sum(prep),
        "group": group,
        "probe": sha(probe),
        "source": info["model"],
        "variables": stats,
    }
    if not audit:
        dump(file, row)
    require(read(file.read_bytes()) == row, k)
    return row


def main(src, d, b, group, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    ref = registry()
    require(sha(frozen(ref)) == PIN, "fixed inputs")
    require(group in ("compact", "pilot", "full"), "group")
    if group != "compact":
        ref = {
            k: r for k, r in ref.items() if k.startswith("10-") == (group == "pilot")
        }

    def stamp():
        return [sha(x.read_bytes()) for x in (b, Path(shutil.which("NuSMV")))]

    tools = stamp()
    require(
        tools
        == [
            "2835fe0fde99ebcdc5dc2914b5829164c12be2fed383c47a1534a2490f8c8279",
            "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f",
        ],
        "tools",
    )
    if not audit:
        d.mkdir()
    rows = {}
    with ThreadPoolExecutor(min(16, len(ref))) as pool:
        jobs = {
            pool.submit(bench, src, d, b, k, r, group, audit): k for k, r in ref.items()
        }
        for j in as_completed(jobs):
            k = jobs[j]
            rows[k] = j.result()
            rec = rows[k]["result"]
            print(
                group,
                k,
                rec["elapsed_ms"],
                rec.get("unknown", rec.get("errors")),
                flush=True,
            )
    require(tools == stamp(), "version")
    data = {"tools": tools, "pin": PIN, "group": group, "rows": rows, "limit": LIMIT}
    p = d / "results.json"
    if not audit:
        dump(p, data)
    require(read(p.read_bytes()) == data, "archive")
    bad = [
        k
        for k, v in rows.items()
        if v["result"].get("errors") or (group != "full" and v["result"].get("unknown"))
    ]
    require(not bad, bad)


if __name__ == "__main__":
    main(
        *(Path(s).resolve() for s in sys.argv[1:4]), sys.argv[4], "--audit" in sys.argv
    )
