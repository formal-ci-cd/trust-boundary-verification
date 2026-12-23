"""Replay archived synthetic cases through the route-specific public CLI."""

import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v248"))
from check248 import DENIED, bind, checks, dump, encode, parse, read, require, run, sha
from evaluate import panel
from trace165 import decode, witness

P = Path(__file__).with_name("results.json")
KEYS = ["P1", "P2", "P2w"]


def inputs():
    out = {}
    for k, files, target, g, e in panel():
        other = k.startswith("v186-")
        s, t = target["source"], target["receiver"]
        require(s == g[target["generation"]], k)
        q = {
            "from_job": s["job"],
            "from_step": s["step_index"],
            "to_job": t["job"],
            "to_step": t["step_index"],
            "name": "note" if other else "parcel",
        }
        cfg = read(files["settings.json"])
        new = {**files, "settings.json": encode({**cfg, "denied_artifact_route": q})}
        for group in ["v186", "sensitivity"] if other else ["v181"]:
            out[group + "-" + k] = (group, new, q, {n: e[n] for n in KEYS})
    require(len(out) == 148, "panel")
    return out


def trial(d, b, x, audit):
    group, files, q, _ = x
    cmds = checks(b)
    if group == "v186":
        cmds["compile"].append("--assume-upload-input")
    if not audit:
        d.mkdir()
        for k, f in files.items():
            (d / k).write_bytes(f)
    require(all((d / k).read_bytes() == f for k, f in files.items()), "fixture")
    result = {}
    for tag in ("compile", "normal"):
        c = cmds[tag]
        p = d / (tag + ".json")
        log = d / (tag + ".log")
        if not audit:
            r = run(c, d, tag)
            dump(p, {**r, "hash": sha(log.read_bytes())})
        rec = read(p.read_bytes())
        require(rec["cmd"] == c and rec["hash"] == sha(log.read_bytes()), "command")
        if rec["code"] != 0:
            return {
                "unknown": tag,
                "exit": rec["code"],
                "detail": log.read_text(errors="replace")[:250],
            }
    try:
        m = read((d / "pair.smv.map.json").read_bytes())
        rep = read((d / "normal.log").read_bytes())
        raw = (d / "normal.txt").read_bytes()
        result.update(
            model=sha((d / "pair.smv").read_bytes()),
            log=sha(raw),
            diagnostics=sorted({r["code"] for r in m["ir"]["diagnostics"]}),
        )
        require(
            rep["status"].startswith("completed-")
            and rep["initial_states_nonempty"]
            and rep["ctl_initial_states_nonempty"]
            and rep["exit_code"] == 0,
            "premise",
        )
        require(
            m["primary_property"] == DENIED[1]
            and m["disable_cancel_input"]
            and m["require_artifact_selection"],
            "settings",
        )
        binding = m["run_pair"]["denied_artifact_route"]
        o, r, h, _ = bind(m, q)
        require(
            [binding[t] for t in ["object", "received", "history", "rule"]]
            == [o, r, h, q],
            "location",
        )
        answers, blocks = parse(raw.decode(), m)
        values = {v["expression"]: v["value"] for v in rep["properties"]}
        require(
            len(values) == len(rep["properties"]) == len(answers)
            and all(values[m["properties"][n]] is (not y) for n, y in answers.items()),
            "answers",
        )
        result["answer"] = {
            k: answers[n] for k, n in zip(KEYS, DENIED[:3], strict=True)
        }
        if result["answer"]["P2"]:
            block = blocks[DENIED[1]]
            [hit] = witness(block, m, "p2")
            require(hit[1] == o, "generation")
            xs, us = decode(block)
            end = hit[3] - 1
            [rc] = [v for v in m["object_receipts"] if v["received"] == r]
            slot = int(us[end - 1][f"choice_j{rc['job']}_s{rc['step']}"])
            require(
                xs[end][h] == "TRUE"
                and slot == 1 + [v["id"] for v in m["objects"]].index(o),
                "chosen",
            )
            result["witness"] = [*hit, slot]
    except (ValueError, KeyError, IndexError) as e:
        result.update(unknown="audit", detail=str(e))
    return result


def score(raw):
    rows = raw["rows"]
    ref = inputs()
    require(rows.keys() == ref.keys(), "keys")
    counts = {}
    for key, row in rows.items():
        group, _, _, expected = ref[key]
        n = counts.setdefault(group, Counter())
        n["cases"] += 1
        if "unknown" in row:
            n["unknown"] += 1
            print(key, row.get("detail", "")[:120])
            continue
        obs = row["answer"]
        require(
            obs.keys() == expected.keys()
            and all(type(v) is bool for v in obs.values())
            and ("witness" in row) == obs["P2"],
            key,
        )
        n.update(obs)
        n["matched"] += obs == expected
        if obs != expected:
            print(key, obs, expected)
    for k, v in sorted(counts.items()):
        print(k, dict(v))


def main(d, b, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    ref = inputs()
    if not audit:
        d.mkdir()

    def stamp():
        return {
            "binary": sha(b.read_bytes()),
            "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
        }

    meta = stamp()
    with ThreadPoolExecutor(8) as pool:
        rows = dict(
            zip(
                ref,
                pool.map(lambda k: trial(d / k, b, ref[k], audit), ref),
                strict=True,
            )
        )
    require(meta == stamp(), "tools")
    raw = {"meta": meta, "rows": rows}
    if not audit:
        dump(d / "results.json", raw)
    require(read((d / "results.json").read_bytes()) == raw, "audit")
    score(raw)


if __name__ == "__main__":
    if len(sys.argv) <= 2:
        score(read((P if len(sys.argv) == 1 else Path(sys.argv[1])).read_bytes()))
    else:
        main(Path(sys.argv[1]), Path(sys.argv[2]).resolve(), "--audit" in sys.argv)
