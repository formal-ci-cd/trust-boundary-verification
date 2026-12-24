"""Replay the same receipt and per-step queries under forced serial and fully concurrent schedules."""

import gzip
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / k) for k in ("v366", "v353", "v344")]
import observe344 as legacy
import public353 as public
import test366 as mixed
from test366 import digest, encode, group, read, reference, require

TOOLS = [mixed.BINARY, mixed.full.SOLVER]


def scenarios():
    out = {}
    for k, r in mixed.full.stimuli().items():
        size = len(k.split("-")[0])
        for mode, letter in [("sequential", "F"), ("parallel", "B")]:
            key = k + "-" + size * letter
            if letter == "F":
                y = reference.inputs(k + "-B" + "F" * (size - 1))
                src = y["source.yml"].decode()
                require(
                    src.count("        background: true\n") == 1
                    and src.endswith("      - wait-all:\n"),
                    "source",
                )
                y["source.yml"] = (
                    src.replace("        background: true\n", "")
                    .removesuffix("      - wait-all:\n")
                    .encode()
                )
                want = reference.expected(key)
            else:
                y = group.inputs(k)
                want = dict(r["expected"])
                want.update({f"child{i}_skipped": False for i in range(size)})
            entry = {"inputs": {n: digest(b) for n, b in y.items()}, "expected": want}
            out[key] = (mode, entry, y)
    return out


def samples(reg):
    for k in sorted(reg):
        layout, soft, rights, _ = k.split("-")
        if rights == "01" and soft in (
            "0" * len(layout),
            "0" + "1" * (len(layout) - 1),
        ):
            yield k


def compare_controls(rows, config):
    require(rows.keys() == config.keys(), "control coverage")
    total = Counter()
    for k, (bits, *hashes) in rows.items():
        mode, r, _ = config[k]
        want = r["expected"]
        require(
            len(hashes) == 4 and all(len(bytes.fromhex(h)) == 32 for h in hashes),
            "hashes",
        )
        require(bits == "".join(str(int(want[n])) for n in sorted(want)), k)
        total[(mode, "rows")] += 1
        total[(mode, "questions")] += len(want)
    return total


def check(result):
    require(
        result["tools"] == TOOLS
        and result["view"]
        == digest((HERE.parents[2] / "tools/visualizer/model.py").read_bytes()),
        "version",
    )
    config = scenarios()
    menu = result["controls"]
    print("controls", compare_controls(menu, config))
    controls = result["legacy"]
    require(
        controls.keys() == legacy.registry().keys()
        and legacy.sha(legacy.encode(legacy.registry())) == legacy.PIN,
        "old suite",
    )
    for k, v in controls.items():
        if k == "sync-composite":
            require("呼出しid" in v.get("rejection", ""), k)
        elif k in ("background", "after", "all", "two", "two-reverse", "parallel"):
            require(v["receipt"] == [True, True], k)
        elif legacy.registry()[k]["sequential"] or k == "before":
            require(v["receipt"] == [True, False], k)
        else:
            require("unsupported-step-scheduling" in v.get("rejection", ""), k)
    _, reg = mixed.panel()
    traces = result["traces"]
    require(set(samples(reg)) == traces.keys() and len(traces) == 98, "traces")
    stats = Counter()
    for k, record in traces.items():
        model, meta, log, classes, obs = record
        want = reg[k]["expected"]
        expected = {
            "boundary_outcome_" + t: public.expected(want, t) for t in ("saved", "sent")
        }
        require(
            all(len(bytes.fromhex(h)) == 32 for h in (model, meta, log))
            and digest(public.encode(expected)) == classes,
            "summary",
        )
        require(
            obs["actions"] >= obs["paths"] > 0
            and 0 <= obs["nonascending"] <= obs["paths"],
            "witness",
        )
        stats.update(obs)
    print("old", len(controls), "traces", len(traces), dict(stats), flush=True)


def trace(d, b, k, r, audit):
    y = reference.inputs(k)
    smv, m = mixed.original(d / ("origin-" + k), b, y, audit)
    return public.trial(d / ("trace-" + k), b, k, (y, r, digest(smv), digest(m)), audit)


def run(d, b, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def stamp():
        return [digest(file.read_bytes()) for file in (b, Path(shutil.which("NuSMV")))]

    require(stamp() == TOOLS, "tool")
    if not audit:
        d.mkdir()
    v = digest((HERE.parents[2] / "tools/visualizer/model.py").read_bytes())
    old = {k: legacy.trial(d, b, k, y, audit) for k, y, _ in legacy.cases()}
    _, reg = mixed.panel()
    cases = scenarios()
    output = {"tools": TOOLS, "view": v, "legacy": old}

    def task(k):
        mode, r, y = cases[k]
        return mixed.one(d, b, k, r, audit, control=mode, files=y)

    pilot = {k: r for k, r in cases.items() if k.rsplit("-", 1)[0] in mixed.full.PILOT}
    with ThreadPoolExecutor(4) as pool:
        rows = dict(zip(pilot, pool.map(task, pilot), strict=True))
        print("pilot", compare_controls(rows, pilot), flush=True)
        left = sorted(cases.keys() - rows.keys())
        rows.update(zip(left, pool.map(task, left), strict=True))
        output["controls"] = rows
        print("rechecked", compare_controls(rows, cases), flush=True)
        futures = {k: pool.submit(trace, d, b, k, reg[k], audit) for k in samples(reg)}
        output["traces"] = {k: j.result() for k, j in futures.items()}
    require(stamp() == TOOLS, "binary")
    check(output)
    path = d / "results.json.gz"
    if not audit:
        path.write_bytes(gzip.compress(encode(output), mtime=0))
    require(read(gzip.decompress(path.read_bytes())) == output, "storage")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        check(read(gzip.decompress((HERE / "results.json.gz").read_bytes())))
    else:
        run(
            Path(sys.argv[1]).resolve(),
            Path(sys.argv[2]).resolve(),
            "--audit" in sys.argv,
        )
