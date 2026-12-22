"""Lift a full reachable state from a fixed toy model to two marked continuations."""

import json
import re
import shutil
import sys
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v181"))
from check181 import bind, check_witness, queries
from panel import commands, dump, need, read, run, sha
from paths import vector
from score import answer_logs
from trace165 import decode

PIN = "cbbc36fa674756876158b3c94985bb9c0528ab7d03abaabff34e7a7f4e4cdd3f"


def snapshot(block, names):
    states, _ = decode(block)
    s = next(s for s in states if s["req165_checkpoint"] == "TRUE")
    return {n: s[n] for n in sorted(names)}


def collect(old):
    data = {}
    hashes = {}
    known = read((old / "answers.json").read_bytes())
    for k, r in known.items():
        a = r["answers"]
        if not (k.endswith("-free") and a["old"] and a["new"]):
            continue
        with zipfile.ZipFile(old / "standard" / (k + ".zip")) as z:
            smv = z.read("query.smv")
            meta = z.read("pair.smv.map.json")
            hashes[k] = [sha(smv), sha(meta)]
            m = read(meta)
            answers, blocks = answer_logs(
                z.read("ctl.log").decode(), z.read("bdd.log").decode(), queries(m, None)
            )
        need(answers["old"] and answers["new"], k)
        text = smv.decode()
        names = vector(text, m)
        for n in ("old", "new"):
            data[k + "-" + n] = (text, m, snapshot(blocks[n], names), a["branch"])
        if a["branch"]:
            body = (old / "nested" / k / "ctl.log").read_text()
            need(sha(body.encode()) == r["sha"], "branch log")
            tag = "-- specification AG !((req165_checkpoint & EF req165_old) & EF req165_new)  is false"
            need(body.count(tag) == 1, k)
            block = body.split(tag)[1].split("-- specification")[0]
            data[k + "-fork"] = (text, m, snapshot(block, names), True)
    need(
        len(data) == 40 and sha(json.dumps(hashes, sort_keys=True).encode()) == PIN,
        "pin",
    )
    return data


def extend(text, v, manifest):
    body = text.split("CTLSPEC AG !req165_initial;")[0]
    need(
        set(v) == vector(text, manifest),
        "complete state",
    )
    need(
        all(
            re.fullmatch(r"[A-Za-z_0-9]+", n) and re.fullmatch(r"[A-Za-z_0-9]+", u)
            for n, u in v.items()
        ),
        "state literal",
    )
    hit = " & ".join(f"({n} = {z})" for n, z in v.items())
    var = "  visited182 : boolean;\n"
    rule = (
        "  init(visited182) := FALSE;\n  next(visited182) := visited182 | ("
        + hit
        + ");\n"
    )
    need(
        body.count("\nVAR\n") == body.count("\nASSIGN\n") == 1
        and "visited182" not in body,
        "schema",
    )
    augmented = body.replace("\nVAR\n", "\nVAR\n" + var).replace(
        "\nASSIGN\n", "\nASSIGN\n" + rule
    )
    need(augmented.replace(var, "").replace(rule, "") == body, "projection")
    spec = {key: "(visited182 & req165_" + key + ")" for key in ("old", "new")}
    augmented += "\nDEFINE\n" + "".join(
        "  req165_pass_" + k + " := " + expr + ";\n" for k, expr in spec.items()
    )
    augmented += "CTLSPEC AG !req165_initial;\n" + "".join(
        "CTLSPEC AG !req165_pass_" + k + ";\n" for k in spec
    )
    return augmented, {"pass_" + k: expr for k, expr in spec.items()}


def one(d, entry, audit):
    text, m, cp, branch = entry
    new, queries182 = extend(text, cp, m)
    cmd = commands(queries182)
    if not audit:
        d.mkdir()
        (d / "query.smv").write_text(new)
        (d / "commands").write_bytes(cmd)
        dump(
            d / "status.json",
            {
                "ctl": run(["NuSMV", "-ctt", "-dynamic", "query.smv"], d, "ctl"),
                "bdd": run(["NuSMV", "-dynamic", "-int"], d, "bdd", cmd),
            },
        )
    need(
        (d / "query.smv").read_text() == new and (d / "commands").read_bytes() == cmd,
        "text",
    )
    need(
        all(x["code"] == 0 for x in read((d / "status.json").read_bytes()).values()),
        "execution",
    )
    ans, blocks = answer_logs(
        (d / "ctl.log").read_text(), (d / "bdd.log").read_text(), queries182
    )
    traces = {}
    _, targets = bind(m)
    for role in ["old", "new"]:
        tag = "pass_" + role
        if not ans[tag]:
            continue
        block = blocks[tag]
        hit = check_witness(block, m, role, targets)
        chain, actions = decode(block)
        index = next(i for i, x in enumerate(chain) if x["visited182"] == "TRUE")
        need(0 < index < hit[2] - 1, "order")
        need(all(chain[index - 1][n] == z for n, z in cp.items()), "missing checkpoint")
        step = next(
            i
            for i in range(index, len(actions))
            if actions[i]["actor"] == "1" and chain[i]["pc_j0"] == "s3"
        )
        outcome = bytes.fromhex(chain[step + 1]["outcome_j0_s3"][1:]).decode()
        traces[role] = {
            "received_object": hit[0],
            "state": index,
            "receipt": hit[2],
            "second": outcome,
        }
    return {
        "branch": branch,
        "trace": traces,
        "n": len(cp),
        "hash": sha(json.dumps(cp, sort_keys=True).encode()),
        "logs": [sha((d / (n + ".log")).read_bytes()) for n in ["ctl", "bdd"]],
    }


def main(old, d, audit):
    source = collect(old)
    if not audit:
        d.mkdir()

    def worker(key):
        try:
            return one(d / key, source[key], audit)
        except (KeyError, ValueError, StopIteration) as e:
            return {"unknown": str(e)}

    with ThreadPoolExecutor(4) as pool:
        rows = dict(zip(source, pool.map(worker, source), strict=True))
    c = Counter()
    mismatch = []
    unknown = {}
    for key, v in rows.items():
        if "unknown" in v:
            unknown[key] = v["unknown"]
            continue
        c["queries"] += 2
        c["traces"] += len(v["trace"])
        c["fork"] += key.endswith("fork")
        c["fork_both"] += key.endswith("fork") and len(v["trace"]) == 2
        c["either"] += len(v["trace"]) == 2
        if key.endswith("fork") and len(v["trace"]) != 2:
            mismatch.append(key)
        if not key.endswith("fork"):
            role = key.split("-")[-1]
            if role not in v["trace"] or (not v["branch"] and len(v["trace"]) > 1):
                mismatch.append(key)
    result = {
        "pin": PIN,
        "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
        "counts": c,
        "mismatch": mismatch,
        "unknown": unknown,
        "examples": {
            k: rows[k] for k in ["c24-free-fork", "c26-free-old", "c26-free-new"]
        },
    }
    for p, x in [(d / "rows.json", rows), (d / "results.json", result)]:
        if not audit:
            dump(p, x)
        need(read(p.read_bytes()) == x, "recount")
    print(c, mismatch, Counter(unknown.values()))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), "--audit" in sys.argv)
