"""Explain the four one-line contrasts with SAT-completed and re-executed prefixes."""

import resource
import shutil
import sys
import zipfile
from itertools import product
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v273"), str(V / "v264")]
sys.path.insert(0, str(V / "v191"))
from series import frozen, require, sha
from traces264 import complete_log, completion, dump, frames, preserves, read, run, xml

C = 8


def schedule(tag, accept):
    a = []
    for t in range(11 if accept else 10):
        step = t - 1
        a.append(
            {
                "actor": "1" if t < 9 else "2",
                "cancel_job": "0",
                "operation_success": "TRUE",
                "artifact_delete_j0_s5": str(step == 5 and tag != "early").upper(),
                "artifact_delete_j0_s6": str(step == 6).upper(),
                "artifact_delete_j0_s7": str(step == 7 and tag == "replace").upper(),
                "choice_j1_s0": "3" if t == 10 else "0",
            }
        )
    return a


def replay(d, m, key, tag, prefix, audit):
    early = tag == "early"
    accept = early or (key[2] == "R" and tag == "keep")
    a = schedule(tag, accept)
    raw = xml(a, 0 if early else C, prefix)
    req = d / (tag + ".xml")
    cmd = ["NuSMV", "-int"]
    meta = d / (tag + ".json")
    if not audit:
        req.write_bytes(raw)
        dump(meta, run(cmd, d, tag, completion(tag)))
    call = read(meta.read_bytes())
    require(
        req.read_bytes() == raw and call["cmd"] == cmd and call["code"] == 0, (key, tag)
    )
    log = (d / (tag + ".log")).read_bytes()
    complete_log(log.decode(), len(a) + 1)
    full = (d / (tag + "-full.xml")).read_bytes()
    xs, us = frames(full, m, True)
    preserves(frames(raw, m, False), (xs, us))
    require(us == a, "input")
    state, end = xs[C], xs[-1]
    rule = m["run_pair"]["denied_artifact_route"]
    obj = rule["object"]
    require(
        obj == "object_2"
        and xs[C - 1][obj] == "FALSE"
        and state[obj] == state[obj + "_untrusted"] == "TRUE"
        and state["pc_j0"] == "s7"
        and state["had_failure_j0"] == str(early).upper(),
        "save",
    )
    require(
        xs[C + 1][obj] == str(tag != "replace").upper()
        and xs[C + 1]["object_3"] == str(tag == "replace").upper(),
        "last step",
    )

    def status(k):
        return bytes.fromhex(end[k + "_j0_s7"][1:]).decode()

    result = status("outcome")
    conclusion = status("conclusion")
    require(
        result == {"early": "skipped", "replace": "success", "keep": "failure"}[tag]
        and conclusion == ("success" if tag == "keep" and key[2] == "K" else result),
        "status",
    )
    require(
        end["pc_j0"] == ("failed" if accept else "done")
        and end["pc_j1"] == ("done" if accept else "skipped"),
        "end",
    )
    require(
        end[rule["received"]]
        == end[rule["history"]]
        == end[rule["received"] + "_untrusted"]
        == str(accept).upper()
        and all(
            end[r["received"]] == "FALSE"
            for r in m["object_receipts"]
            if r["object"] != obj
        ),
        "delivery",
    )
    return (
        xs,
        us,
        {
            "initial": sha(frozen(xs[0])),
            "state": sha(frozen(state)),
            "prefix": sha(frozen([xs[: C + 1], us[:C]])),
            "outcome": result,
            "conclusion": conclusion,
            "producer": end["pc_j0"],
            "consumer": end["pc_j1"],
            "third_received": accept,
            "trace": sha(full),
            "log": sha(log),
        },
    )


def cases(d, b, key, ref, audit):
    ctl = ref[key]
    work = d / key
    with zipfile.ZipFile(d / (key + "-2.zip")) as z:
        m = read(z.read("pair.smv.map.json"))
        if not audit:
            work.mkdir()
            (work / "all.smv").write_bytes(z.read("pair.smv"))
        require((work / "all.smv").read_bytes() == z.read("pair.smv"), "same model")
    x, u, k = replay(work, m, key, "keep", None, audit)
    y, v, r = replay(work, m, key, "replace", x, audit)
    z, w, e = replay(work, m, key, "early", x, audit)
    require(
        x[: C + 1] == y[: C + 1] and u[:C] == v[:C] and k["prefix"] == r["prefix"],
        "same prefix",
    )
    require(
        x[0] == z[0] and x[C] != z[C] and z[:6] == x[:6] and u[:6] == w[:6],
        "early failure",
    )
    require(
        [p for p in u[C] if u[C][p] != v[C][p]] == ["artifact_delete_j0_s7"], "decision"
    )
    return {
        "model": ctl["model"],
        "ctl": ctl["observed"],
        "variables": len(x[0]),
        "keep": k,
        "replace": r,
        "early": e,
    }


def main(d, b, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    ref = read((d / "bdd.json").read_bytes())
    require(len(ref) == 8, "panel")
    rows = {}
    for first, last, write in product("RA", "KR", "01"):
        key = first + "A" + last + "-failure-" + write
        rows[key] = cases(d, b, key, ref[key], audit)
    result = {
        "rows": rows,
        "binary": sha(b.read_bytes()),
        "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
    }
    if not audit:
        dump(d / "results.json", result)
    require(read((d / "results.json").read_bytes()) == result, "results")
    print(len(rows), "models,", len(rows) * 3, "traces,", len(rows) * 14, "BDD answers")


if __name__ == "__main__":
    main(
        Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), "--audit" in sys.argv
    )
