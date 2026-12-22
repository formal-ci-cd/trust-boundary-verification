"""Only the pinned synthetic v186 and v181 fixtures. No workflow execution."""

import json
import re
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v181"), str(V / "v165")]
from design181 import digest, dump, generate, need, plan
from panel import NAMES, read, run
from trace165 import decode, step, witness

PIN = "0caa2bcf8b6ac78448c00662749057b0f3dddeb90d739373c8dd103beee44937"
PRIOR = "6f9ec12fd192a0f5f3e5842765227bd5e0b918aa97785ffbc44bc61284474e79"


def panel():
    data = (V / "v186/cases.json").read_bytes()
    need(digest(data) == PIN, "v186 input")
    cases = read(data)["cases"]
    settings = generate("always", False, "either", False, "free")["settings.json"]
    for c in cases:
        files = {
            n: c[k].encode() for n, k in zip(NAMES, ["source_yaml", "receiver_yaml"])
        }
        files["settings.json"] = settings
        yield c["id"], files, c["target"], c["generations"], c["expected"]
    prev = plan()
    need(
        digest((json.dumps(prev, sort_keys=True, indent=2) + "\n").encode()) == PRIOR,
        "old design",
    )
    for k, r in prev.items():
        e = r["expected"]
        g = {t: {"job": "send", "step_index": s} for t, s in [("old", 1), ("new", 3)]}
        target = {
            "generation": "old",
            "source": g["old"],
            "receiver": {"job": "receive", "step_index": 0},
        }
        yield (
            k,
            generate(*r["params"]),
            target,
            g,
            {
                "P1": True,
                "P2": e["old"],
                "P2w": e["old"] and r["params"][3],
                "P2a": {t: e[t] for t in g},
                "P2b": e["branch"],
            },
        )


def parse(log, m):
    need(
        "No deadlock state exists" in log
        and not re.search(
            r"\b(error|undefined|aborting|fatal|syntax error)\b", log, re.IGNORECASE
        ),
        "execution",
    )
    names = {e: k for k, e in m["properties"].items()}
    need(len(names) == len(m["properties"]), "aliased expressions")
    answers, blocks = {}, {}
    names["FALSE"] = "initial"
    for block in re.split(r"(?m)^-- specification ", log)[1:]:
        expression, _, truth = block.splitlines()[0].strip().rpartition(" is ")
        tag = names[expression.strip()]
        need(
            tag not in answers and truth in ("false", "true"), "duplicate or bad answer"
        )
        answers[tag] = truth == "false"
        blocks[tag] = block
    need(
        answers.keys() == set(names.values()) and answers.pop("initial"),
        "initial or missing",
    )
    return answers, blocks


def evaluate(m, target, g, log):
    results, blocks = parse(log, m)
    q = m["run_pair"]["artifact_queries"]

    def possible(symbol):
        return results["no_" + symbol]

    def job(which, obs):
        [j] = [
            i
            for i, v in enumerate(m["ir"]["jobs"])
            if v["run"] == which and v["id"] == obs["job"]
        ]
        return (j, obs["step_index"])

    receiver = job(1, target["receiver"])
    gen = target["generation"]
    need(g[gen] == target["source"], "wrong target")
    by = {"old": None, "new": None}
    evidence, receipts, stored, writable = {}, {}, {}, {}
    for label, loc in g.items():
        if not loc:
            continue
        source = job(0, loc)
        [oid] = [o["id"] for o in m["objects"] if (o["job"], o["step"]) == source]
        [r] = [
            r["received"]
            for r in m["object_receipts"]
            if r["object"] == oid and (r["job"], r["step"]) == receiver
        ]
        receipts[label] = r
        saved = q["saves"][oid]
        stored[label] = possible(saved)
        if stored[label]:
            states, actions = decode(blocks["no_" + saved])
            i = next(i for i, s in enumerate(states) if s[oid] == "TRUE")
            need(
                i > 0
                and states[i][oid + "_untrusted"] == "TRUE"
                and states[i]["fork_r0"] == "TRUE",
                "origin",
            )
            step(states, actions, i, *source)
        by[label] = possible(q["restored"][r])
        writable[label] = possible(q["writable"][r])
        need(stored[label] >= by[label] >= writable[label], "lineage implication")
        for column, active in [("restored", by[label]), ("writable", writable[label])]:
            if active:
                hits = witness(
                    blocks["no_" + q[column][r]],
                    m,
                    "write" if column == "writable" else "p2",
                )
                need(len(hits) == 1 and hits[0][1] == oid, "receipt mismatch")
                evidence[label + "_" + column] = hits[0][1:]
    need(
        possible("pr_object_restored") == any(by.values())
        and possible("pr_object_restored_contents_write") == any(writable.values()),
        "aggregate",
    )
    branch = ready = together = None
    if g["new"]:
        [pair] = q["branches"]
        need(
            [pair[k + "_receipt"] for k in ["earlier", "later"]]
            == [receipts["old"], receipts["new"]],
            "pair",
        )
        ready = possible(pair["checkpoint"])
        together = possible(pair["together"])
        branch = results[pair["no_branch_property"]]
        need(not branch or ready and all(by.values()), "branch implication")
    else:
        need(not q["branches"], "unexpected pair")
    return {
        "P1": stored[gen],
        "P2": by[gen],
        "P2w": writable[gen],
        "P2a": by,
        "P2b": branch,
    }, {
        "ready": ready,
        "together": together,
        "evidence": evidence,
        "stored": stored,
        "writable": writable,
    }


def control(text):
    return "".join(
        x
        for x in text.splitlines(True)
        if not x.startswith(("  pr_gen_", "CTLSPEC NAME no_pr_gen_"))
    )


def one(b, root, item, audit, extra=()):
    k, files, target, g, expected = item
    d = root / k
    if not audit:
        d.mkdir()
        for n, blob in files.items():
            (d / n).write_bytes(blob)
    need(all((d / n).read_bytes() == blob for n, blob in files.items()), "input")
    for mode in ("objects", "generations"):
        p = d / (mode + ".json")
        cmd = [
            b,
            "compile",
            *NAMES[:2],
            "--scenario",
            NAMES[2],
            "--trace-run-pair",
            "0:1",
            "--trace-pr-placement",
            mode,
            *extra,
            "--output",
            mode + ".smv",
        ]
        if not audit:
            dump(p, run(cmd, d, mode))
        r = read(p.read_bytes())
        need(r["cmd"] == list(map(str, cmd)), "command")
        if r["code"] != 0:
            return {"unknown": "conversion " + mode}
    text = (d / "generations.smv").read_text()
    need(control(text) == (d / "objects.smv").read_text(), "transition difference")
    m = read((d / "generations.smv.map.json").read_bytes())
    old = read((d / "objects.smv.map.json").read_bytes())
    for key in ("variables", "objects", "object_receipts", "ir"):
        need(m[key] == old[key], key)
    need(
        all(m["properties"].get(k) == v for k, v in old["properties"].items()),
        "properties",
    )
    diagnostics = sorted({x["code"] for x in m["ir"]["diagnostics"]})
    probe = text + "\nTRANS cancel_job = 0\nCTLSPEC FALSE;\n"
    cmd = ["NuSMV", "-dynamic", "-ctt", "query.smv"]
    if not audit:
        (d / "query.smv").write_text(probe)
        dump(d / "rc.json", run(cmd, d, "query"))
    rec = read((d / "rc.json").read_bytes())
    need(rec["cmd"] == cmd and (d / "query.smv").read_text() == probe, "solver input")
    out = {
        "same_transitions": True,
        "diagnostics": diagnostics,
        "expected": expected,
        "hashes": {f.name: digest(f.read_bytes()) for f in d.iterdir()},
    }
    if rec["code"] != 0:
        return {**out, "unknown": "solver " + str(rec["code"])}
    try:
        values, extra = evaluate(m, target, g, (d / "query.log").read_text())
        out.update(answers=values, **extra)
    except (ValueError, KeyError, IndexError, StopIteration) as e:
        out["unknown"] = "binding or evidence: " + repr(e)
    return out


def main(d, b, audit):
    if not audit:
        d.mkdir()
    work = list(panel())
    need(len(work) == len({k for k, *_ in work}) == 128, "inputs")
    with ThreadPoolExecutor(4) as pool:
        rows = dict(
            zip(
                [k for k, *_ in work],
                pool.map(lambda it: one(b, d, it, audit), work),
                strict=True,
            )
        )
    out = {
        "binary": digest(b.read_bytes()),
        "solver": digest(Path(shutil.which("NuSMV")).read_bytes()),
    }
    for group, prefix in [("new", "v186"), ("prior", "c")]:
        sub = {k: r for k, r in rows.items() if k.startswith(prefix)}
        accepted = {k: r for k, r in sub.items() if "answers" in r}
        out[group] = {
            "n": len(sub),
            "same": sum(r.get("same_transitions", False) for r in sub.values()),
            "answers": len(accepted),
            "unknown": {k: r["unknown"] for k, r in sub.items() if "unknown" in r},
            "mismatches": [
                k for k, r in accepted.items() if r["expected"] != r["answers"]
            ],
            "diagnostics": Counter(
                n for r in sub.values() for n in r.get("diagnostics", [])
            ),
            "ready": Counter(str(r["ready"]) for r in accepted.values()),
            "together": sum(r["together"] is True for r in accepted.values()),
            "witnesses": sum(len(r["evidence"]) for r in accepted.values()),
        }
        print(
            group,
            {
                k: v if k != "unknown" else Counter(v.values())
                for k, v in out[group].items()
            },
        )
    for name, value in [("rows", rows), ("results", out)]:
        p = d / (name + ".json")
        if not audit:
            dump(p, value)
        need(read(p.read_bytes()) == value, "recount")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]).resolve(), "--audit" in sys.argv)
