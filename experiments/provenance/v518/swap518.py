"""Replay identical saved prefixes across two graphs with the same labeled degrees."""

import gzip
import shutil
import sys
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / x) for x in ("v516", "v510", "v490")]
from archive490 import delta, expand, fingerprint
from entry510 import (
    PROPS,
    complete_log,
    completion,
    encode,
    frames,
    normalize,
    preserves,
    read,
    replay,
    require,
    restart,
    run_process,
    sha,
    verify,
    xml,
)
from threshold516 import cases, inputs, signature, tools

WANTED = {
    "116-free": ("GM", "G", "G"),
    "125-free": ("GM", "GM", "G"),
    "116-always": ("M", "G", "G"),
    "125-always": ("M", "M", "G"),
}


def schedule(i):
    return [i] * 4 + [j for j in range(1, 4) if j != i for _ in range(3)] + [0] * 3


def make(d, raw, m, i):
    (d / "all.smv").write_bytes(raw)
    us = [
        {"actor": str(j + 1), "operation_success": "TRUE", "cancel_job": "0"}
        for j in schedule(i)
    ]
    xs = [{} for _ in range(len(us) + 1)]
    xs[-1] = {"object_0": "TRUE"}
    xml(d / "prefix.xml", xs, us)
    cmd = d / "cmd"
    cmd.write_bytes(completion("prefix"))
    log = d / "begin.log"
    r = run_process(["NuSMV", "-int"], d, log, cmd, limit=120)
    require(not r["exit"] and not r["timeout"], log.read_text()[-200:])
    complete_log(log.read_text(), len(xs))
    result = frames((d / "prefix-full.xml").read_bytes(), m, True)
    preserves((xs, us), result)
    return result


def attest(d, raw, xs, us):
    with TemporaryDirectory(dir=d) as tmp:
        w = Path(tmp)
        (w / "pair.smv").write_bytes(raw)
        return replay(w, xs, us, False)[:2]


def task(d, src, b, i, key, xs, us):
    d.mkdir()
    require(
        all(
            (src / n).read_bytes() == v for n, v in inputs(*cases("rest")[key]).items()
        ),
        key,
    )
    raw = (src / "pair.smv").read_bytes()
    m = read((src / "pair.smv.map.json").read_bytes())
    cert = attest(d, raw, xs, us)
    smv, core = restart(raw, m, xs[-1])
    updated = {
        **m,
        "primary_property": "q_G",
        "properties": {"q_" + c: q for c, q in PROPS.items()},
    }
    (d / "pair.smv").write_bytes(smv)
    (d / "pair.smv.map.json").write_bytes(encode(updated))
    want = WANTED[key][i - 1]
    result = verify(d, b, updated, "pin", {"q_" + c: c not in want for c in PROPS}, 300)
    require("unknown" not in result, result)
    joined = {}
    for w in read((d / "pin.json").read_bytes())["witnesses"]:
        [c] = [c for c, q in PROPS.items() if w["property"] == q]
        ys, vs, loops = normalize(w["states"], updated)
        require(not loops and ys[0] == xs[-1] and c not in joined, c)
        joined[c] = [delta(ys), delta(vs), attest(d, raw, xs[:-1] + ys, us + vs)]
    return {
        "source": sha(raw),
        "prefix": cert,
        "probe": sha(smv),
        "core": core,
        "result": result,
        "joined": joined,
    }


def run(work, src, b):
    require(
        tools() == [sha(x.read_bytes()) for x in (b, Path(shutil.which("NuSMV")))],
        "pins",
    )
    anchor = src / "125-always"
    data = {}
    for i in (2, 1, 3):
        d = work / str(i)
        d.mkdir()
        xs, us = make(
            d,
            (anchor / "pair.smv").read_bytes(),
            read((anchor / "pair.smv.map.json").read_bytes()),
            i,
        )
        rows = {key: task(d / key, src / key, b, i, key, xs, us) for key in WANTED}
        data[str(i)] = {"states": delta(xs), "actions": delta(us), "rows": rows}
    doc = {"tools": tools(), "plan": sha((D / "plan.md").read_bytes()), "results": data}
    with (work / "paths.json.gz").open("xb") as f:
        f.write(gzip.compress(encode(doc), mtime=0))
    check(doc, read((src / "results.json").read_bytes()))


def check(doc, reference):
    require(
        doc["tools"] == reference["tools"] == tools()
        and doc["plan"] == sha((D / "plan.md").read_bytes())
        and doc["results"].keys() == {"1", "2", "3"},
        "binding",
    )
    totals = Counter()
    for first, t in doc["results"].items():
        i = int(first)
        xs, us = expand(t["states"]), expand(t["actions"])
        require(
            len(xs) == len(us) + 1 == 14
            and [int(u["actor"]) - 1 for u in us] == schedule(i),
            first,
        )
        require(
            xs[4][f"object_{i}"] == "TRUE"
            and xs[-2]["object_0"] == "FALSE"
            and xs[-1]["object_0"] == "TRUE",
            first,
        )
        for j in range(1, 4):
            require(
                (xs[-1][f"outcome_j{j}_s1"] == "v73756363657373") == (j == i)
                and (xs[-1][f"artifact_pending_j{j}_s1"] == "TRUE") == (j != i),
                j,
            )
        require(t["rows"].keys() == WANTED.keys(), first)
        for key, r in t["rows"].items():
            ref = reference["rows"][key]
            require(
                ref["raw"] == r["source"]
                and ref["inputs"] == signature(inputs(*cases("rest")[key]))
                and r["prefix"][0] == fingerprint(xs, us),
                key,
            )
            require(
                set(r["joined"]) == set(WANTED[key][i - 1])
                and r["result"]["paths"].keys() == {"q_" + c for c in r["joined"]},
                key,
            )
            totals.update(anchors=1, answers=3)
            for c, (dy, dv, cert) in r["joined"].items():
                ys, vs = expand(dy), expand(dv)
                require(
                    ys[0] == xs[-1]
                    and len(ys) == 1 + len(vs)
                    and fingerprint(ys, vs) == r["result"]["paths"]["q_" + c][4]
                    and fingerprint(xs[:-1] + ys, us + vs) == cert[0],
                    c,
                )
                end = ys[-1]
                require(
                    all(
                        end[f"pc_j{j}"] in ("done", "failed", "skipped")
                        for j in range(9)
                    ),
                    key,
                )
                require(
                    (end["object_0"] == "TRUE") == (c == "G")
                    and end["pc_j8"] == "done",
                    c,
                )
                totals.update(paths=1, steps=len(us) + len(vs))
    print(totals)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        check(
            read(gzip.decompress((D / "paths.json.gz").read_bytes())),
            read((V / "v516/rest.json").read_bytes()),
        )
    else:
        work, src, b = map(Path, sys.argv[1:])
        run(work, src, b.resolve())
