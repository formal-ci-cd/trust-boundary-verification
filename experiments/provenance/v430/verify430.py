"""Check that selected AG answers match the frozen runs and replay the new JSON verbatim."""

import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from itertools import repeat
from pathlib import Path
from tempfile import TemporaryDirectory

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v429"))
from audit429 import SOLVER, dump, inputs, read, require, run_process, sha
from replay427 import normalize, replay
from select410 import NAMES, receipt

PINS = [(D / "compiler.sha256").read_text().strip(), SOLVER]
STAGES = ["pilot", "rest", "scale"]


def targets(g):
    out = {}
    for k, (stage, model, mapping, opts) in inputs(g).items():
        [(_, _, file, pin)] = [a for a in opts if a[0] in ("ag", "scale")]
        out[k] = (stage, model, mapping, file, pin)
    return out


def one(root, b, prior, g, item):
    k, (stage, model, mapping, filename, pin) = item
    d = root / k
    d.mkdir()
    orig = prior / stage / k
    raw = (orig / "pair.smv").read_bytes()
    meta = (orig / "pair.smv.map.json").read_bytes()
    old = (orig / filename).read_bytes()
    require([sha(x) for x in (raw, meta, old)] == [model, mapping, pin], "input")
    m = read(meta)
    prev = read(old.split(b"--- verification summary ---\n")[1])
    (d / "pair.smv").write_bytes(raw)
    (d / "pair.smv.map.json").write_bytes(meta)
    limit = 43200 if g == "scale" else 300
    args = [
        str(b),
        "verify",
        "pair.smv",
        "--job-order",
        "--monolithic",
        "--ag-only",
        "--timeout",
        str(limit),
        "--log",
        "new.log",
        *[v for n in NAMES[:2] for v in ("--property", n)],
    ]
    log = d / "result.log"
    obs = run_process(args, d, log, limit=limit + 90)
    dump(d / "call.json", obs)
    require(not obs["timeout"] and obs["exit"] == 0, (k, obs["exit"]))
    r = read(log.read_bytes())
    require(
        r["status"] == prev["status"] == "completed-with-unknown-coverage"
        and r["initial_states_nonempty"] is True
        and r["ctl_initial_states_nonempty"] is True
        and r["properties"] == prev["properties"]
        and r["selected_properties"] == prev["selected_properties"]
        and r["ag_inputs_replayed"] is True,
        "verification",
    )
    results = {}
    for n, expr in prev["selected_properties"].items():
        [v] = [p["value"] for p in r["properties"] if p["expression"] == expr]
        if v:
            continue
        [w] = [x for x in r["witnesses"] if x["property"] == expr]
        [oldw] = [x for x in prev["witnesses"] if x["property"] == expr]
        xs, us, _ = normalize(w["states"], m)
        oldxs, oldus, _ = normalize(oldw["states"], m)
        with TemporaryDirectory(dir=d) as tmp:
            tmp = Path(tmp)
            (tmp / "pair.smv").write_bytes(raw)
            xml, log_hash, *_ = replay(tmp, xs, us, False)
        path = receipt(
            m, w["states"], n == NAMES[1], "sample" if g == "scale" else "report"
        )
        results[n] = [len(us), xs == oldxs, us == oldus, xml, log_hash, path]
    require(len(results) == len(r["witnesses"]) == len(prev["witnesses"]), "count")
    return k, {
        "origin": pin,
        "elapsed_ms": obs["elapsed_ms"],
        "result": obs["log"],
        "paths": results,
    }


def check(g, doc, *, pins=PINS):
    expected = targets(g)
    require(doc["tools"] == pins and doc["rows"].keys() == expected.keys(), "tools")
    totals = Counter()
    for k, row in doc["rows"].items():
        require(
            row["origin"] == expected[k][-1]
            and len(bytes.fromhex(row["result"])) == 32
            and row["elapsed_ms"] > 0,
            "source",
        )
        require(
            NAMES[0] in row["paths"] and row["paths"].keys() <= set(NAMES[:2]), "query"
        )
        for n, (steps, same_x, same_u, xml, log, path) in row["paths"].items():
            require(
                len(bytes.fromhex(xml)) == len(bytes.fromhex(log)) == 32
                and 0 < path[-2] < path[-1] <= steps
                and (n == NAMES[0] or path[4] == "write"),
                "witness",
            )
            totals.update(
                traces=1,
                transitions=steps,
                same_states=int(same_x),
                changed_inputs=int(not same_u),
            )
        totals["settings"] += 1
    print(g, dict(totals), flush=True)
    return totals


def main(root, b, old, g, *, pins=PINS):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def tools():
        return [sha(t.read_bytes()) for t in (b, Path(shutil.which("NuSMV")))]

    require(tools() == pins, "tools")
    for prev in STAGES[: STAGES.index(g)]:
        check(prev, read((root / prev / "results.json").read_bytes()), pins=pins)
    d = root / g
    d.mkdir()
    rows = {}
    with ProcessPoolExecutor(8) as pool:
        for k, r in pool.map(
            one, repeat(d), repeat(b), repeat(old), repeat(g), targets(g).items()
        ):
            rows[k] = r
            if len(rows) % 100 == 0 or g == "scale":
                print(k, len(rows), r["elapsed_ms"], flush=True)
    doc = {"tools": tools(), "rows": rows}
    check(g, doc, pins=pins)
    dump(d / "results.json", doc)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        main(
            Path(sys.argv[1]),
            Path(sys.argv[2]).resolve(),
            Path(sys.argv[3]),
            sys.argv[4],
        )
    else:
        import gzip

        print(
            sum(
                (
                    check(g, read(gzip.decompress((D / (g + ".json.gz")).read_bytes())))
                    for g in STAGES
                ),
                Counter(),
            )
        )
