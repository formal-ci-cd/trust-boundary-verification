"""Compare the complete VAR and FROZENVAR vectors of concrete archived witnesses."""

import sys
import zipfile
from collections import Counter
from pathlib import Path

from check181 import dump, need, queries, read
from score import answer_logs
from trace165 import decode


def vector(text, m):
    names = {n for n, v in m["variables"].items() if v["kind"] in ("VAR", "FROZENVAR")}
    block = text.split("\nDEFINE\n", 1)[0]
    declaration = set()
    section = None
    for line in block.splitlines():
        if line in ("VAR", "FROZENVAR", "IVAR"):
            section = line
        elif section in ("VAR", "FROZENVAR") and line.strip():
            need(" : " in line, "declaration")
            declaration.add(line.split(" : ", 1)[0].strip())
    need(names == declaration and names, "binding")
    return names


def inspect(d, k):
    with zipfile.ZipFile(d / "standard" / (k + ".zip")) as f:
        m = read(f.read("pair.smv.map.json"))
        variables = vector(f.read("query.smv").decode(), m)
        ans, blocks = answer_logs(
            f.read("ctl.log").decode(), f.read("bdd.log").decode(), queries(m, None)
        )
    need(ans["old"] and ans["new"], k)
    states = {}
    traces = {}
    for n in ("old", "new"):
        chain, iv = decode(blocks[n])
        cp = next(
            i
            for i, s in enumerate(chain)
            if s["pc_j0"] == "s2" and s["pc_j1"] == "waiting"
        )
        need(chain[cp]["req165_checkpoint"] == "TRUE", k)
        states[n] = {key: chain[cp][key] for key in variables}
        step = next(
            i
            for i in range(cp, len(iv))
            if chain[i]["pc_j0"] == "s3" and iv[i]["actor"] == "1"
        )
        outcome = bytes.fromhex(chain[step + 1]["outcome_j0_s3"][1:]).decode()
        traces[n] = {
            "save": cp + 1,
            "second": step + 2,
            "receipt": len(chain),
            "outcome": outcome,
        }
    changed = [
        key for key in sorted(variables) if states["old"][key] != states["new"][key]
    ]
    return {"count": len(variables), "changed": changed, "traces": traces}


def audit(d):
    result = read((d / "answers.json").read_bytes())
    stats = Counter()
    pairs = {}
    for k, r in sorted(result.items()):
        ans = r["answers"]
        if not (ans["old"] and ans["new"]):
            continue
        pairs[k] = inspect(d, k)
        group = "free" if k.endswith("free") else "fixed"
        stats[group] += 1
        stats[group + "_equal"] += not pairs[k]["changed"]
        if not pairs[k]["changed"]:
            need(ans["branch"], "same state contradicts CTL")
    proven = {}
    for k in pairs:
        if k.endswith("free") and result[k]["answers"]["branch"]:
            # A matching pair in a fixed-head control establishes both continuations
            # in that control, not necessarily in the free model. Keep them separate.
            proven[k] = [
                kk for kk in pairs if kk.startswith(k[:4]) and not pairs[kk]["changed"]
            ]
    return {
        "stats": stats,
        "matched_pairs": proven,
        "examples": {k: pairs[k] for k in ["c24-free", "c24-topic", "c26-free"]},
    }


if __name__ == "__main__":
    out = audit(Path(sys.argv[1]))
    if len(sys.argv) > 2:
        dump(Path(sys.argv[2]), out)
    else:
        need(
            read((Path(__file__).parent / "paths.json").read_bytes()) == out, "recount"
        )
    print(out)
