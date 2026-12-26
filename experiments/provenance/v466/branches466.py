"""Use all state variables to anchor CTL continuations. Replay joined paths on the unaltered model."""

import gzip
import re
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from itertools import repeat
from pathlib import Path
from tempfile import TemporaryDirectory

D = Path(__file__).resolve().parent
sys.path[:0] = [str(D.parent / v) for v in ("v427", "v433", "v444", "v442")]
from design442 import encode
from replay427 import normalize, replay
from trial433 import dump, read, require, run, run_process, sha
from trial444 import PINS

TOOLS = [(D.parent / "v456/compiler.sha256").read_text().strip(), PINS[1]]
PILOT = "free-NR-001-SFrw-0"
NAMES = {"G": "gain", "P": "plain", "M": "missing"}


def panel(g):
    measured = read((D.parent / "v462/measured.json").read_bytes())
    pairs = measured["v442"]["split"]["examples"]
    rows = {}
    for version in (444, 456):
        for tag in ("pilot", "rest"):
            data = (D.parent / f"v{version}/{tag}.json.gz").read_bytes()
            require(
                sha(data) == measured["sha256"][str(version)][tag + ".json.gz"],
                "record",
            )
            for k, v in read(gzip.decompress(data))["rows"].items():
                if version == 444:
                    rows[k] = [tag, v["inputs"], v["model"]]
                elif k.startswith("v442/"):
                    row = rows[k[5:]]
                    require(row[-1] == v[0], k)
                    row.append(v[1])
    out = {}
    for k, (alt, points) in pairs.items():
        if (g == "pilot") != (k == PILOT):
            continue
        for site, difference in points.items():
            i, phase = site.split(":")
            require(phase == "saved" and i in ("0", "1"), "scope")
            for case, patterns in zip((k, alt), difference, strict=True):
                for pat in patterns:
                    tag = f"{case}-{i}-{pat}"
                    require(tag not in out and pat in ("G", "P", "GM", "PM"), "pattern")
                    out[tag] = (case, *rows[case], i, pat)
    return out


def verify(d, b, name, expr, extra):
    f = d / (name + ".json")
    cmd = [
        str(b),
        "verify",
        name + ".smv",
        "--timeout",
        "120",
        "--log",
        name + ".log",
        "--job-order",
        "--monolithic",
        *extra,
    ]
    rec = run_process(cmd, d, f, limit=150)
    require(rec["exit"] == 0 and not rec["timeout"], (name, f.read_text()[-180:]))
    report = read(f.read_bytes())
    require(
        report["status"] == "completed-with-unknown-coverage"
        and report["initial_states_nonempty"]
        is report["ctl_initial_states_nonempty"]
        is True,
        "domain",
    )
    vals = {p["expression"]: not p["value"] for p in report["properties"]}
    traces = {w["property"]: w["states"] for w in report["witnesses"]}
    require(
        set(vals) == set(expr.values())
        and len(vals) == len(expr)
        and traces.keys() == {e for e, v in vals.items() if v},
        "answers",
    )
    return {k: traces.get(v) for k, v in expr.items()}, rec["log"]


def run_case(root, prior, b, item):
    label, (k, g, inputs, prev, pin, i, pat) = item
    src = prior / g / k
    d = root / label
    d.mkdir()
    files = {
        n: (src / n).read_bytes() for n in ("source.yml", "reader.yml", "settings.json")
    }
    require(
        sha(encode({n: sha(v) for n, v in files.items()})) == inputs
        and sha((src / "pair.smv").read_bytes()) == prev,
        k,
    )
    for n, v in files.items():
        (d / n).write_bytes(v)
    cmd = [
        str(b),
        "compile",
        "source.yml",
        "reader.yml",
        "--scenario",
        "settings.json",
        "--compare-initial-outcomes",
        "--exact-receipt-outcomes",
        "--output",
        "full.smv",
    ]
    require(run(cmd, d, "build")["code"] == 0, k)
    raw = (d / "full.smv").read_bytes()
    meta = read((d / "full.smv.map.json").read_bytes())
    require(sha(raw) == pin, k)
    p = "delivery_object_" + i + "_"
    save = p + "saved"
    q = "no_" + save + "_entry_exact_" + "_".join(NAMES[v] for v in pat)
    traces, h0 = verify(d, b, "full", {q: meta["properties"][q]}, ["--property", q])
    witness = traces[q]
    xs, us, _ = normalize(witness, meta)
    cut = next(t for t, s in enumerate(witness) if s["values"][save] == "TRUE")
    x = xs[cut]
    require(
        cut > 0
        and xs[cut - 1]["object_" + i] == "FALSE"
        and x["object_" + i] == "TRUE",
        "edge",
    )
    require(
        all(
            re.fullmatch(r"[a-zA-Z_0-9]+", n) and re.fullmatch(r"[a-zA-Z_0-9]+", v)
            for n, v in x.items()
        ),
        "atoms",
    )
    anchor = " & ".join(f"({n} = {v})" for n, v in sorted(x.items()))
    targets = {"entry": "AG !tbv_entry"}
    targets.update({c: f"AG !(tbv_entry & EF {p}{name})" for c, name in NAMES.items()})
    core = raw.split(b"CTLSPEC NAME ", 1)[0]
    probe = (
        core
        + f"DEFINE\n  tbv_entry := {anchor};\n".encode()
        + b"".join(
            f"CTLSPEC NAME probe_{n} := {v};\n".encode() for n, v in targets.items()
        )
    )
    (d / "probe.smv").write_bytes(probe)
    dump(
        d / "probe.smv.map.json",
        {
            **meta,
            "properties": {"probe_" + n: v for n, v in targets.items()},
            "primary_property": "probe_entry",
        },
    )
    traces, h1 = verify(d, b, "probe", targets, [])
    require(
        traces["entry"] is not None and "".join(c for c in NAMES if traces[c]) == pat,
        (label, "rechecked"),
    )
    evidence = {}
    for c in pat:
        path = traces[c]
        states, actions, _ = normalize(path, meta)
        at = states.index(x)
        require(
            path[-1]["values"][p + NAMES[c]] == "TRUE" and at < len(states) - 1,
            (label, c, "termination"),
        )
        joined = xs[:cut] + states[at:]
        steps = us[:cut] + actions[at:]
        with TemporaryDirectory(dir=d) as temp:
            temp = Path(temp)
            (temp / "pair.smv").write_bytes(raw)
            doc, log, *_ = replay(temp, joined, steps, False)
        evidence[c] = [len(steps), doc, log]
    return label, [
        pin,
        len(x),
        cut,
        sha(encode(x)),
        sha(encode([xs[: cut + 1], us[:cut]])),
        sha(probe),
        h0,
        h1,
        evidence,
    ]


def check(g, doc):
    ref = panel(g)
    require(doc["rows"].keys() == ref.keys() and doc["tools"] == TOOLS, "keys")
    totals = Counter()
    for name, (pin, n, cut, *hashes, paths) in doc["rows"].items():
        require(
            pin == ref[name][4]
            and n > 0
            and cut > 0
            and len(hashes) == 5
            and all(len(bytes.fromhex(h)) == 32 for h in hashes),
            name,
        )
        require(set(paths) == set(ref[name][-1]), name)
        for count, a, b in paths.values():
            require(
                count > cut and len(bytes.fromhex(a)) == len(bytes.fromhex(b)) == 32,
                name,
            )
            totals.update(paths=1, steps=count)
        totals.update(entries=1, absence=3 - len(paths), paired=int(len(paths) > 1))
    print(g, totals, flush=True)
    return totals


def measure(root, prior, b, g):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    require(
        [sha(p.read_bytes()) for p in (b, Path(shutil.which("NuSMV")))] == TOOLS,
        "tools",
    )
    if g == "rest":
        check("pilot", read((root / "pilot/results.json").read_bytes()))
    d = root / g
    d.mkdir()
    with ProcessPoolExecutor(6) as pool:
        rows = dict(
            pool.map(run_case, repeat(d), repeat(prior), repeat(b), panel(g).items())
        )
    doc = {"tools": TOOLS, "rows": rows}
    dump(d / "results.json", doc)
    check(g, doc)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        print(
            sum(
                (
                    check(g, read((D / f"{g}.json").read_bytes()))
                    for g in ("pilot", "rest")
                ),
                Counter(),
            )
        )
    else:
        measure(
            Path(sys.argv[1]),
            Path(sys.argv[2]),
            Path(sys.argv[3]).resolve(),
            sys.argv[4],
        )
