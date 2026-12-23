"""Diagnose the two frozen prerequisite comparisons using the original models."""

import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v225"))
from observe import cases, parse, read, require, run, save, sha


def query(m, raw, special, before):
    core, sep, tail = raw.partition("CTLSPEC NAME ")
    require(sep and all(l.startswith(sep) for l in (sep + tail).splitlines()), "tail")
    require(
        m["require_artifact_selection"] and core.count("TRANS cancel_job = 0") == 0,
        "conditions",
    )
    jobs = m["ir"]["jobs"]
    defs = {
        "end": " & ".join(
            f"(pc_j{j} in {{done,failed,skipped,cancelled}})" for j in range(len(jobs))
        ),
        "yes": "h243_end & pr_object_restored",
        "no": "h243_end & !pr_object_restored",
    }
    spec = {
        "end": "AG !h243_end",
        "yes": "AG !h243_yes",
        "no": "AG !h243_no",
        "restore": "AG !pr_object_restored",
    }
    if special:
        byid = {j["id"]: i for i, j in enumerate(jobs)}
        defs["f"] = (
            f"pc_j{byid['prepare']} = failed & pc_j{byid['pack']} = waiting & pc_j{byid['receive']} = waiting"
        )
        spec.update(
            f="AG !h243_f",
            f_yes="AG !(h243_f & EF h243_yes)",
            f_no="AG !(h243_f & EF h243_no)",
            fork="AG !((h243_f & EF h243_yes) & EF h243_no)",
        )
        frozen = [
            k
            for k, v in m["variables"].items()
            if k.startswith("unknown_") and v["kind"] == "FROZENVAR"
        ]
        require(len(frozen) == int(before), "frozen")
        if before:
            for t, neg in [("on", ""), ("off", "!")]:
                defs[t] = f"h243_f & {neg}{frozen[0]}"
                spec[t] = "AG !h243_" + t
                for end in ["yes", "no"]:
                    spec[t + "_" + end] = f"AG !(h243_{t} & EF h243_{end})"
    probe = (
        core
        + "TRANS cancel_job = 0\nDEFINE\n"
        + "".join(f"  h243_{k} := ({v});\n" for k, v in defs.items())
        + "CTLSPEC FALSE;\n"
        + "".join(f"CTLSPEC {s};\n" for s in spec.values())
    )
    return probe.encode(), spec


def main(old, new, d, audit):
    before = read((V / "v225/answers.json").read_bytes())
    after = before | read((V / "v226/observations.json").read_bytes())["changed"]
    if not audit:
        d.mkdir()
    rows = {}
    for k, files, _, tag in cases():
        if tag != "independent":
            continue
        rows[k] = {}
        for role, root, ref in [("before", old, before), ("after", new, after)]:
            home = root / k
            require(
                all((home / n).read_bytes() == v for n, v in files.items()), "inputs"
            )
            raw = (home / "pair.smv").read_bytes()
            require(sha(raw) == ref[k]["model"], "prior")
            m = read((home / "pair.smv.map.json").read_bytes())
            probe, spec = query(
                m, raw.decode(), k in ("v224-12", "v224-13"), role == "before"
            )
            wd = d / (k + "-" + role)
            cmd = ["NuSMV", "-dynamic", "-ctt", "-dcx", "probe.smv"]
            if not audit:
                wd.mkdir()
                (wd / "probe.smv").write_bytes(probe)
                save(wd / "call.json", run(cmd, wd, "ctl"))
            call = read((wd / "call.json").read_bytes())
            require(
                (wd / "probe.smv").read_bytes() == probe
                and call["cmd"] == cmd
                and call["code"] == 0,
                "solver",
            )
            log = (wd / "ctl.log").read_bytes()
            answers, _ = parse(log.decode(), {"properties": spec})
            rows[k][role] = {
                "model": sha(raw),
                "probe": sha(probe),
                "log": sha(log),
                "answers": answers,
            }
    require(len(rows) == 20, "size")
    if not audit:
        save(d / "results.json", rows)
    require(rows == read((d / "results.json").read_bytes()), "summary")
    print(
        len(rows),
        [
            k
            for k, r in rows.items()
            if r["before"]["answers"]["no"] != r["after"]["answers"]["no"]
        ],
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:4]), "--audit" in sys.argv)
