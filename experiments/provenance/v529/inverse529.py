"""Change only the asserted terminal polarity on fully fixed receiver traces."""

import gzip
import re
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path.insert(0, str(V / "v525"))
from matched525 import (
    MODES,
    PINS,
    encode,
    expand,
    group,
    load,
    read,
    require,
    run_process,
    schedule,
    sha,
    terminal,
    xml,
)

COMMAND = b"read_model -i pair.smv\ngo_bmc\nread_trace fixed.xml\nexecute_traces -e sat 1\nquit -x\n"


def measure(root, src, panel, old, name, mode, audit):
    tag = name + "-" + mode
    d = root / tag
    if not audit:
        d.mkdir()
    r = old[name]
    branch = r["branches"][mode]
    send, _, rx = schedule(*panel[name])
    xs = expand(r["states"])[:-1] + expand(branch["tail"])
    us = send + rx[: 2 if mode == "skip" else 3]
    require(
        len(xs) == len(us) + 1
        and [
            i
            for i, x in enumerate(xs)
            if x["pc_j9"] == "skipped" and x["pc_j10"] in ("skipped", "done")
        ]
        == [len(us)],
        tag,
    )
    raw = (src / tag / "pair.smv").read_bytes()
    pos = terminal(raw, mode)
    inv = terminal(raw, "read" if mode == "base" else "base")
    require(
        sha(raw) == branch["model"]
        and sha(pos) == branch["control"]
        and inv != pos
        and pos[len(raw) :].replace(b"!", b"") == inv[len(raw) :].replace(b"!", b""),
        tag,
    )
    if not audit:
        xml(d / "fixed.xml", xs, us)
        (d / "pair.smv").write_bytes(inv)
        (d / "cmd").write_bytes(COMMAND)
    require(
        sha((d / "fixed.xml").read_bytes()) == branch["cert"][0]
        and (d / "pair.smv").read_bytes() == inv
        and (d / "cmd").read_bytes() == COMMAND,
        tag,
    )
    log = d / "result.log"
    if not audit:
        obs = run_process(["NuSMV", "-int"], d, log, d / "cmd", limit=120)
        (d / "cost.json").write_bytes(encode(obs))
    t = read((d / "cost.json").read_bytes())
    require(t["log"] == sha(log.read_bytes()), tag)
    s = log.read_text()
    t.update(
        seed=branch["cert"][0],
        control=branch["control"],
        opposite=sha(inv),
        length=len(us),
        loads=s.count("Trace is stored at 1 index"),
        rejections=s.count("execution failed"),
        accepted=s.count("execution completed successfully."),
        issues=bool(
            re.search(r"\b(error|aborting|undefined|invalid|fatal)\b", s, re.IGNORECASE)
        ),
        steps=re.findall(r"(?m)^([0-9]+) steps performed\.$", s),
    )
    return t


def check(g, doc):
    old = load(V / f"v525/{g}.json.gz")["rows"]
    require(
        doc["solver"] == PINS[1]
        and doc["plan"] == sha((D / "plan.md").read_bytes())
        and doc["rows"].keys() == {n + "-" + a for n in old for a in MODES},
        g,
    )
    c = Counter()
    for tag, t in doc["rows"].items():
        n, mode = tag.rsplit("-", 1)
        r = old[n]["branches"][mode]
        require(
            t["seed"] == r["cert"][0]
            and t["control"] == r["control"] != t["opposite"]
            and t["length"] == len(old[n]["states"]) + len(r["tail"]) - 2,
            tag,
        )
        if t["exit"] or t["timeout"] or t["issues"] or t["loads"] != 1:
            c["unknown"] += 1
        elif t["accepted"]:
            c["accepted"] += 1
        elif t["rejections"] == 1:
            c["rejected"] += 1
        else:
            c["unknown"] += 1
    print(g, c, flush=True)
    require(c["rejected"] == len(doc["rows"]), g)


def run(root, src, g, audit):
    require(sha(Path(shutil.which("NuSMV")).read_bytes()) == PINS[1], "solver")
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    if g == "rest":
        check("pilot", load(root / "pilot.json.gz"))
    old = load(V / f"v525/{g}.json.gz")["rows"]
    d = root / g
    if not audit:
        d.mkdir()
    panel = group(g)
    tasks = [(n, m) for n in panel for m in MODES]
    with ThreadPoolExecutor(20) as pool:
        out = pool.map(lambda z: measure(d, src / g, panel, old, *z, audit), tasks)
        rows = dict(zip((n + "-" + m for n, m in tasks), out, strict=True))
    doc = {"rows": rows, "solver": PINS[1], "plan": sha((D / "plan.md").read_bytes())}
    p = root / (g + ".json.gz")
    if not audit:
        with p.open("xb") as f:
            f.write(gzip.compress(encode(doc), mtime=0))
    require(load(p) == doc, "audit")
    check(g, doc)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        for g in ("pilot", "rest"):
            check(g, load(D / (g + ".json.gz")))
    else:
        w, s, g, *flags = sys.argv[1:]
        require(flags in ([], ["--audit"]), "flags")
        run(Path(w), Path(s), g, bool(flags))
