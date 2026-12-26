"""Compare the effect of changing one token assumption on a fixed trace and on all paths."""

import gzip
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from itertools import repeat
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

D = Path(__file__).resolve().parent
sys.path[:0] = [str(D.parent / v) for v in ("v450", "v451", "v264", "v427", "v433")]
from deltas451 import fetch
from proof450 import NAME, PINS, sample
from replay427 import normalize, xml
from trial433 import dump, parse, read, require, run_process, sha

FLAG = "send_write_tokens"
PILOT = {
    "free-RR-111-SFrw-u",
    "ab-NR-111-SAwr-u",
    "ab-NN-111-SFrw-u",
    "ab-RR-001-AFrw-u",
}


def panel(g):
    require(g in ("pilot", "rest"), "stage")
    rows = {}
    for source in ("pilot", "rest"):
        observed = fetch(450, source)
        for k, (_, model, mapping, pred) in sample(source).items():
            if not k.endswith("-u") or (k in PILOT) != (g == "pilot"):
                continue
            require(observed[k]["normal"][0] == str(int(pred[NAME])), "origin")
            rows[k] = (
                source,
                model,
                mapping,
                observed[k],
                [pred[NAME], pred["no_delivery_object_0_sent_entry_gain"]],
            )
    require(len(rows) == (4 if g == "pilot" else 380), "settings")
    return rows


def probe(d, raw, expr, value):
    prefix = raw.split(b"CTLSPEC NAME ", 1)[0]
    query = (
        prefix + f"INIT {FLAG} = {value}\nCTLSPEC FALSE;\nCTLSPEC {expr};\n".encode()
    )
    (d / "query.smv").write_bytes(query)
    log = d / "result.log"
    info = run_process(
        ["NuSMV", "-mono", "-dcx", "-ctt", "query.smv"], d, log, limit=120
    )
    require(
        not info["timeout"]
        and info["exit"] == 0
        and info["log"] == sha(log.read_bytes()),
        "query",
    )
    got, _ = parse(log.read_text(), {"properties": {NAME: expr}})
    return [got[NAME], sha(query), info["log"]]


def flip(d, raw, m, src, mode, row):
    data = (src / (mode + ".json")).read_bytes()
    require(sha(data) == row[1], "path source")
    [path] = read(data)["witnesses"]
    states, us, _ = normalize(path["states"], m)
    xml(d / "previous.xml", states, us)
    require(sha((d / "previous.xml").read_bytes()) == row[2]["xml"], "trace")
    old = states[0][FLAG]
    require(old in ("TRUE", "FALSE") and all(s[FLAG] == old for s in states), "fixed")
    xs = [
        dict(s, send_write_tokens="TRUE" if old == "FALSE" else "FALSE") for s in states
    ]
    xml(d / "flip.xml", xs, us)
    (d / "pair.smv").write_bytes(raw)
    cmd = d / "verify.cmd"
    cmd.write_text(
        "read_model -i pair.smv\ngo_bmc\nread_trace flip.xml\nexecute_traces -e sat 1\nshow_traces -p 4 -o result.xml 1\nquit -x\n"
    )
    log = d / "trace.log"
    run = run_process(["NuSMV", "-int"], d, log, cmd, limit=90)
    text = log.read_text()
    require(
        not run["timeout"]
        and run["exit"] == 0
        and text.count("Trace 1 execution completed successfully.") == 1
        and f"{len(us)} steps performed." in text.splitlines(),
        "execution",
    )
    full = (d / "result.xml").read_bytes()
    final = ET.fromstring(full).findall("node")[-1]
    values = {v.attrib["variable"]: v.text for v in final.find("state")}
    require(all(values.get(n, v) == v for n, v in xs[-1].items()), "endpoint")
    require(
        values[FLAG] == xs[0][FLAG]
        and values["pr_object_restored_contents_write"] == "TRUE",
        "write receipt",
    )
    return [
        old,
        values["pr_artifact_boundary"],
        sha((d / "flip.xml").read_bytes()),
        sha(full),
        run["log"],
    ], states


def one(work, prior, item):
    k, (source, model, mapping, row, _) = item
    src = prior / source / k
    raw = (src / "pair.smv").read_bytes()
    meta = (src / "pair.smv.map.json").read_bytes()
    require([sha(raw), sha(meta)] == [model, mapping], k)
    m = read(meta)
    out = {"queries": [], "flip": []}
    paths = []
    for value in ("FALSE", "TRUE"):
        with TemporaryDirectory(dir=work) as tmp:
            out["queries"].append(probe(Path(tmp), raw, m["properties"][NAME], value))
    if row["normal"][2]:
        for mode in ("normal", "ag"):
            with TemporaryDirectory(dir=work) as tmp:
                proof, xs = flip(Path(tmp), raw, m, src, mode, row[mode])
                out["flip"].append(proof)
                paths.append([{n: v for n, v in s.items() if n != FLAG} for s in xs])
        require(paths[0] == paths[1], (k, "other states"))
    return k, out


def check(g, doc):
    rows = panel(g)
    require(doc["solver"] == PINS[1] and doc["rows"].keys() == rows.keys(), "tools")
    totals = Counter()
    for k, r in doc["rows"].items():
        _, _, _, orig, want = rows[k]
        got = [x[0] for x in r["queries"]]
        require(
            got == want
            and all(type(v) is bool for v in got)
            and all(len(bytes.fromhex(h)) == 32 for q in r["queries"] for h in q[1:]),
            (k, got, want),
        )
        totals["both" if got[1] else "false_only" if got[0] else "neither"] += 1
        require(len(r["flip"]) == (2 if got[0] else 0), k)
        if not got[0]:
            continue
        origin = orig["normal"][2]["from"]
        tokens = [v[0] for v in r["flip"]]
        for token, after, *hashes in r["flip"]:
            require(
                after == ("TRUE" if origin == 0 else "FALSE")
                and (origin == 0 or token == "FALSE")
                and len(hashes) == 3
                and all(len(bytes.fromhex(h)) == 32 for h in hashes),
                k,
            )
        totals["different_initial"] += tokens[0] != tokens[1]
        totals["trace_stays"] += origin == 0
        totals["trace_lost_but_another"] += origin == 1 and got[1]
        totals["trace_lost_all"] += origin == 1 and not got[1]
    print(g, dict(totals), flush=True)
    return totals


def run(work, previous, g):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    require(sha(Path(shutil.which("NuSMV")).read_bytes()) == PINS[1], "solver")
    if g == "rest":
        check("pilot", read((work / "pilot/results.json").read_bytes()))
    d = work / g
    d.mkdir()
    with ProcessPoolExecutor(8) as pool:
        rows = dict(pool.map(one, repeat(d), repeat(previous), panel(g).items()))
    doc = {"solver": PINS[1], "rows": rows}
    dump(d / "results.json", doc)
    check(g, doc)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        print(
            sum(
                (
                    check(g, read(gzip.decompress((D / f"{g}.json.gz").read_bytes())))
                    for g in ("pilot", "rest")
                ),
                Counter(),
            )
        )
    else:
        run(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
