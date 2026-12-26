"""Measure without giving the solver expected answers. Keep coverage and differences separate."""

import gzip
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from itertools import repeat
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path[:0] = [str(D.parent / v) for v in ("v431", "v316")]
import design431 as serial
from design431 import encode, sha
from scale316 import dump, order, parse, read, require, run, run_process

PINS = [
    (D / "compiler.sha256").read_text().strip(),
    "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f",
]


def panel(stage, design=serial):
    require(stage in ("pilot", "rest"), "group")
    data = {}
    for k, y, q in design.cases():
        require(
            k not in data
            and k
            and all(c.isalnum() or c in "-_." for c in k)
            and k not in (".", "..")
            and set(y) == {"source.yml", "reader.yml", "settings.json"},
            "key",
        )
        require(
            all(type(b) is bool for b in q.values()) and len(q) in (43, 63),
            "predictions",
        )
        if (k in design.PILOT) == (stage == "pilot"):
            data[k] = (y, q)
    require(
        len(data) > 0 and (stage != "pilot" or data.keys() == set(design.PILOT)),
        "inventory",
    )
    return data


def pin(design=serial):
    prior = read((design.D / "expected.json").read_bytes())
    require(design.snapshot() == prior, "source registration")
    return sha(encode(prior))


def measure(root, b, audit, item, *, parallel=False):
    k, y, names = item
    d = root / k
    if not audit:
        d.mkdir()
        for n, blob in y.items():
            (d / n).write_bytes(blob)
    cmd = [
        str(b),
        "compile",
        "source.yml",
        "reader.yml",
        "--scenario",
        "settings.json",
        "--compare-initial-outcomes",
        "--output",
        "pair.smv",
    ]
    if not audit:
        dump(d / "build.json", run(cmd, d, "build"))
    build = read((d / "build.json").read_bytes())
    require(
        build["cmd"] == cmd
        and all((d / n).read_bytes() == blob for n, blob in y.items()),
        "inputs",
    )
    res = {
        "build": sha((d / "build.log").read_bytes()),
        "inputs": sha(encode({n: sha(v) for n, v in y.items()})),
    }
    if build["code"] != 0:
        return k, {**res, "unknown": "build"}
    smv = (d / "pair.smv").read_bytes()
    meta = (d / "pair.smv.map.json").read_bytes()
    m = read(meta)
    res.update(
        model=sha(smv),
        map=sha(meta),
        diagnostics=[z["code"] for z in m["ir"]["diagnostics"]],
    )
    objects = m["objects"]
    if parallel:
        uploads = [("object_0", 0, 1, "report"), ("object_1", 1, 1, "report")]
        receivers = (2, 3)
    else:
        uploads = [
            (f"object_{i}", 0, i + 1, "report") for i in range((len(names) - 3) // 20)
        ]
        receivers = (1, 2)
    require(
        [(o["id"], o["job"], o["step"], o["name"]) for o in objects] == uploads,
        (k, "objects"),
    )
    require(
        {(r["job"], r["object"]) for r in m["object_receipts"]}
        == {(j, o["id"]) for j in receivers for o in objects},
        (k, "receipts"),
    )
    props = {n: m["properties"][n] for n in names}
    core, mark, tail = smv.partition(b"CTLSPEC NAME ")
    require(
        mark
        and all(line.startswith(mark) for line in (mark + tail).splitlines())
        and all(
            smv.count(f"CTLSPEC NAME {n} := {v};\n".encode()) == 1
            for n, v in props.items()
        ),
        "name binding",
    )
    probe = (
        core
        + b"CTLSPEC FALSE;\n"
        + b"".join(f"CTLSPEC {v};\n".encode() for v in props.values())
    )
    if not audit:
        (d / "probe.smv").write_bytes(probe)
    require((d / "probe.smv").read_bytes() == probe, "input SMV")
    opts = order(d, m, audit, False)
    args = ["NuSMV", "-ctt", "-dcx", "-mono", *opts, "probe.smv"]
    log = d / "result.log"
    if not audit:
        dump(d / "call.json", {"cmd": args, **run_process(args, d, log, limit=180)})
    r = read((d / "call.json").read_bytes())
    require(r["cmd"] == args and r["log"] == sha(log.read_bytes()), "log")
    res.update(
        probe=sha(probe),
        log=r["log"],
        elapsed_ms=r["elapsed_ms"],
        rss_bytes=r["rss_bytes"],
    )
    if r["timeout"] or r["exit"]:
        return k, {**res, "unknown": "timeout" if r["timeout"] else "exit"}
    try:
        a, _ = parse(log.read_text(), {"properties": props})
    except (ValueError, KeyError):
        return k, {**res, "unknown": "response"}
    return k, {
        **res,
        "names": sha(encode(names)),
        "bits": "".join(str(int(a[n])) for n in names),
    }


def check(doc, stage, *, design=serial, pins=PINS):
    ref = panel(stage, design)
    totals = Counter()
    issues = []
    require(
        doc["pin"] == pin(design)
        and doc["tools"] == pins
        and doc["rows"].keys() == ref.keys(),
        "cohort",
    )
    for k, r in doc["rows"].items():
        y, q = ref[k]
        require(
            r["inputs"] == sha(encode({n: sha(v) for n, v in y.items()})), "sources"
        )
        totals.update(settings=1, planned=len(q))
        if "unknown" in r:
            require("bits" not in r, "missing")
            totals.update(unknown_settings=1, unanswered=len(q))
            continue
        require(
            r["names"] == sha(encode(sorted(q)))
            and set(r["bits"]) <= {"0", "1"}
            and all(
                len(bytes.fromhex(r[n])) == 32 for n in ("probe", "map", "model", "log")
            ),
            "records",
        )
        if r["diagnostics"] != ["cache-inventory-closed"]:
            totals["extra_diagnostic"] += 1
        diff = False
        for n, bit in zip(sorted(q), r["bits"], strict=True):
            result = bit == "1"
            totals["answers"] += 1
            if result != q[n]:
                diff = True
                issues.append((k, n, q[n], result))
                totals["observed_only" if result else "expected_only"] += 1
            else:
                totals["agreement"] += 1
        totals["different_settings"] += diff
    print(stage, dict(totals), issues[:3], flush=True)
    return totals


def main(root, b, stage, audit, *, design=serial, pins=PINS, parallel=False):
    from functools import partial

    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def tools():
        return [sha(t.read_bytes()) for t in (b, Path(shutil.which("NuSMV")))]

    require(tools() == pins, "tools")
    if stage == "rest":
        check(
            read((root / "pilot/results.json").read_bytes()),
            "pilot",
            design=design,
            pins=pins,
        )
    prior = pin(design)
    d = root / stage
    if not audit:
        d.mkdir()
    ref = panel(stage, design)
    items = [(k, y, sorted(q)) for k, (y, q) in ref.items()]
    rows = {}
    with ProcessPoolExecutor(12) as pool:
        for k, row in pool.map(
            partial(measure, parallel=parallel),
            repeat(d),
            repeat(b),
            repeat(audit),
            items,
        ):
            rows[k] = row
            if len(rows) % 1000 == 0:
                print(len(rows), flush=True)
    doc = {"tools": tools(), "pin": prior, "rows": rows}
    if not audit:
        dump(d / "results.json", doc)
    require(read((d / "results.json").read_bytes()) == doc, "replay")
    check(doc, stage, design=design, pins=pins)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        main(
            Path(sys.argv[1]),
            Path(sys.argv[2]).resolve(),
            sys.argv[3],
            "--audit" in sys.argv,
        )
    else:
        print(
            sum(
                (
                    check(read(gzip.decompress((D / (g + ".json.gz")).read_bytes())), g)
                    for g in ("pilot", "rest")
                ),
                Counter(),
            )
        )
