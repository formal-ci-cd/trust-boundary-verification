"""Check first receipt against the same edge, with one passive error variable."""

import json
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v6"))
from cohorts import SETS, check, convert, objects, read, sha
from long_order import pack
from records import data, distribution, lines


def augment(src, entries):
    check("v13_" not in src and entries, "fresh")
    bad = []
    initial = []
    for flag, b in entries.items():
        origin = b["received_origin"]
        which = b["job"]
        site = b["step"]
        extra = f" & {b['presence']}" if "presence" in b else ""
        conditions = f"actor = {which + 1} & pc_j{which} = s{site} & {b['source']}{extra} & {b['outcome']} = v73756363657373 & (next({origin}) <-> {b['tag']})"
        bad.extend(
            [
                f"({flag} & !next({flag}))",
                f"({origin} & !next({origin}))",
                f"(next({origin}) & !next({flag}))",
                f"(!{flag} & next({flag}) & !({conditions}))",
            ]
        )
        initial.extend([flag, origin])
    return (
        src
        + f"""
VAR
  v13_error : boolean;
INIT (v13_error <-> {objects.join(initial)})
TRANS (next(v13_error) <-> {objects.join(bad)})
DEFINE
  v13_bad := v3_not_inductive | v13_error;
"""
    )


def commands(goal, k):
    return f"""read_model -i model.smv
go_bmc
echo INITCHECK
check_invar_bmc_inc -a zigzag -k 1 -p "FALSE"
echo PROOF
check_invar_bmc_inc -a zigzag -k {k} -p "!{goal}"
echo END13
quit
""".encode()


def parse(log, rc, goal):
    s = log.decode(errors="replace").replace("NuSMV > ", "")
    if rc or re.search(
        r"error:|type error|undefined|aborting|unknown command|not well typed|cannot assign|syntax error",
        s,
        re.IGNORECASE,
    ):
        return "unknown"
    if re.findall(r"^(INITCHECK|PROOF|END13) *$", s, re.MULTILINE) != [
        "INITCHECK",
        "PROOF",
        "END13",
    ]:
        return "unknown"
    a, b = s.split("PROOF")

    def results(segment):
        return re.findall(r"^-- invariant (\S+) +is (true|false) *$", segment, re.MULTILINE)

    if results(a) != [("FALSE", "false")] or "-> State: 1.1 <-" not in a:
        return "unknown"
    if results(b) == [("!" + goal, "true")]:
        return "proved"
    if results(b) == [("!" + goal, "false")] and "-> State: 2.1 <-" in b and f"{goal} = TRUE" in b:
        return "counterexample"
    return "unknown"


def sample(mode):
    recv = 3 if mode == "late" else 2
    source = "TRUE" if mode != "missing" else "FALSE"
    p = "FALSE" if mode == "origin" else "TRUE"
    init = "TRUE" if mode == "initial" else "FALSE"
    actor = 2 if mode == "actor" else 1
    end = "FALSE" if mode == "clear" else "taken"
    return f"""MODULE main
VAR
  tick : 0..4;
  saved : boolean;
  prior : boolean;
  taken : boolean;
ASSIGN
  init(tick) := 0;
  next(tick) := case tick = 4 : 4; TRUE : (tick + 1) mod 5; esac;
  init(saved) := FALSE;
  next(saved) := tick = 1;
  init(prior) := FALSE;
  next(prior) := prior | saved;
  init(taken) := {init};
  next(taken) := case tick = {recv} : TRUE; TRUE : {end}; esac;
DEFINE
  member := {source};
  tag := TRUE;
  received_tag := taken & {p};
  actor := {actor};
  pc_j0 := case tick = {recv} : 1; TRUE : 0; esac;
  outcome := 1;
  v73756363657373 := 1;
  s0 := 1;
  v3_not_inductive := FALSE;
  old_bad := taken & !prior;
"""


def controls(d):
    d.mkdir()
    results = {}
    for mode in ("normal", "late", "initial", "actor", "clear", "origin", "missing"):
        src = sample(mode)
        r = results[mode] = {}
        for name in ("old_bad", "v13_bad"):
            wd = d / (mode + name)
            wd.mkdir()
            m = (
                src
                if name == "old_bad"
                else augment(
                    src,
                    {
                        "taken": {
                            "job": 0,
                            "step": 0,
                            "source": "saved",
                            "tag": "tag",
                            "presence": "member",
                            "outcome": "outcome",
                            "received_origin": "received_tag",
                        }
                    },
                )
            )
            (wd / "model.smv").write_text(m)
            p = subprocess.run(
                ["NuSMV", "-int"],
                cwd=wd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                input=commands(name, 8),
                timeout=30,
                check=False,
            )
            (wd / "log").write_bytes(p.stdout)
            v = parse(p.stdout, p.returncode, name)
            r[name] = v
            bad = mode == "initial" or (name == "v13_bad" and mode != "normal")
            check(v == ("counterexample" if bad else "proved"), (name, mode, v, p.stdout[-350:]))
            check(
                parse(p.stdout.replace(b"END13", b""), 0, name) == "unknown"
                and parse(p.stdout, 124, name) == "unknown",
                "log corruption",
            )
    print(results)
    (d / "summary.json").write_text(json.dumps(results, indent=2) + "\n")


if __name__ == "__main__" and sys.argv[1] == "controls":
    controls(Path(sys.argv[2]))


def prepare(binary, v6, v8, v11, d):
    d.mkdir()
    meta = []
    for group in ("dev", "confirm"):
        base = v8 / "both" / "bench" / group
        inputs = read(base / "inputs.json")
        check(
            sha(binary) == inputs["compiler"] and sha(base / "reports.jsonl") == inputs["rows"],
            "source",
        )
        folder = Path(SETS[group][1]) if group == "dev" else v6 / SETS[group][1]
        for row in lines(base / "reports.jsonl"):
            if "object" not in row["solver"]:
                continue
            src = folder / (row["input"] + ".yml")
            check(sha(src) == row["input"], "source")
            with tempfile.TemporaryDirectory() as wd:
                p = Path(wd)
                shutil.copyfile(src, p / "input.yml")
                _, m = convert(binary, p, ["./input.yml"], True)
                text = objects.questions(m, (p / "observed.smv").read_text())[0]
            f = base / "object" / f"{row['id']}.smv"
            check(f.read_text() == text and sha(f) == row["solver"]["object"], "model")
            material = {x["id"]: x for x in m["objects"]}
            entries = {}
            for r in m["object_receipts"]:
                obj = material[r["object"]]
                entries[r["received"]] = {
                    "job": r["job"],
                    "step": r["step"],
                    "source": obj["id"],
                    "outcome": f"outcome_j{obj['job']}_s{obj['step']}",
                    "tag": obj["id"] + "_untrusted",
                    "received_origin": r["untrusted"],
                }
            check(
                len(entries) == len(m["object_receipts"])
                and set(entries) == row["graph"]["entries"].keys(),
                "unique records",
            )
            add(f, d, entries, meta, group, row["id"], "object")
    src = v11 / "main"
    for i, r in enumerate(read(src / "index.json")):
        if not r["count"]:
            continue
        f = src / f"{i}.smv"
        check(sha(f) == r["model"] and len(r["entries"]) == r["count"], "member")
        add(f, d, r["entries"], meta, r["group"], r["id"], "member")
    check(len(meta) == 98, "coverage")
    ids = sorted(range(len(meta)), key=lambda j: -(d / f"{j}.smv").stat().st_size)
    (d / "order").write_text("".join(str(n) + "\n" for n in ids))
    (d / "index.json").write_text(json.dumps(meta, indent=2))
    (d / "commands").write_bytes(commands("v13_bad", 3))
    pack(d, [d / "order", d / "commands", d / "index.json", *[d / f"{i}.smv" for i in ids]])


def add(src, d, entries, meta, group, i, kind):
    f = d / f"{len(meta)}.smv"
    f.write_text(augment(src.read_text(), entries))
    meta.append(
        {
            "kind": kind,
            "group": group,
            "id": i,
            "base": sha(src),
            "model": sha(f),
            "bindings": len(entries),
        }
    )


def finish(d):
    m = read(d / "index.json")
    ids = [int(i) for i in (d / "order").read_text().splitlines()]
    check(
        len(m) == 98
        and sorted(ids) == list(range(len(m)))
        and len({(r["kind"], r["group"], r["id"]) for r in m}) == len(m),
        "set",
    )
    files = [d / "order", d / "commands", d / "index.json", *[d / f"{i}.smv" for i in ids]]
    check(
        (d / "commands").read_bytes() == commands("v13_bad", 3)
        and (d / "SHA256SUMS").read_text() == "".join(sha(f) + "  " + f.name + "\n" for f in files),
        "manifest",
    )
    for i, log, z in data(d, ids):
        check(sha(d / f"{i}.smv") == m[i]["model"], "pin")
        m[i].update(**z, verdict=parse(log, z["exit"], "v13_bad"))
    result = {"models": sha(d / "SHA256SUMS"), "logs": sha(d / "traces.tgz")}
    for group in ("dev", "confirm"):
        for kind in ("object", "member"):
            targets = [r for r in m if r["kind"] == kind and r["group"] == group]
            result[group + "-" + kind] = {
                "models": len(targets),
                "bindings": sum(v["bindings"] for v in targets),
                "status": Counter(v["verdict"] for v in targets),
                "exit": Counter(v["exit"] for v in targets),
                "elapsed_ms": distribution([v["elapsed_ms"] for v in targets]),
                "sampled_hwm_kib": distribution(
                    [v["sampled_hwm_kib"] for v in targets if v["sampled_hwm_kib"] is not None]
                ),
            }
            print(group, kind, result[group + "-" + kind]["status"])
    (d / "answers.json").write_text(json.dumps(m, indent=2))
    (d / "results.json").write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")


if __name__ == "__main__" and sys.argv[1] != "controls":
    if sys.argv[1] == "prepare":
        prepare(Path(sys.argv[2]).resolve(), *map(Path, sys.argv[3:]))
    else:
        finish(Path(sys.argv[2]))
