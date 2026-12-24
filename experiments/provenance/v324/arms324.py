"""Retain every transition from the optional witness except the declared deletion choice."""

import sys
from copy import deepcopy
from pathlib import Path

from check324 import DEL
from replay324 import (
    CASE,
    TOOLS,
    V,
    complete_log,
    completion,
    dump,
    encode,
    frames,
    need,
    preserves,
    read,
    run_once,
    tools,
    sha,
    xml,
)

sys.path.insert(0, str(V / "v322"))
from both322 import ARMS, data, probe, vector
from check301 import parse


def trial(d, source, solver, arm, ref, audit):
    folder = d / arm
    if not audit:
        folder.mkdir()
    original = (d / "pair.smv").read_bytes()
    m = read((d / "pair.smv.map.json").read_bytes())
    [(_, files, record)] = [i for i in data() if i[0] == CASE]
    if arm == "success":
        cfg = read(files["settings.json"])
        cfg["assume_overwrite_delete"] = True
        files["settings.json"] = encode(cfg)
        need(sha(files["settings.json"]) == record["success_config"], arm)
        for name, content in files.items():
            p = folder / name
            if not audit:
                p.write_bytes(content)
            need(p.read_bytes() == content, name)
        run_once(
            folder,
            audit,
            [
                str(solver),
                "compile",
                "source.yml",
                "reader.yml",
                "--scenario",
                "settings.json",
                "--output",
                "pair.smv",
            ],
            "build",
        )
        raw = (folder / "pair.smv").read_bytes()
        m = read((folder / "pair.smv.map.json").read_bytes())
        rule = f"TRANS {DEL}\n".encode()
        need(raw.count(rule) == 1 and raw.replace(rule, b"") == original, arm)
    else:
        need(arm == "preselected", arm)
        raw = original
    # Use the exact experimental copy and CTL probes from v322.
    payload, props = probe(arm, {"willow"}, m, raw)
    if arm == "preselected":
        m["variables"][DEL]["kind"] = "FROZENVAR"
    path = folder / "probe.smv"
    if not audit:
        path.write_bytes(payload)
    need(path.read_bytes() == payload, "panel")
    run_once(folder, audit, ["NuSMV", "-ctt", "-dcx", "-dynamic", "probe.smv"], "ctl")
    log = (folder / "ctl.log").read_bytes()
    answers, _ = parse(log.decode(), {"properties": props})
    bits = "".join(str(int(answers[t])) for t in props)
    need(
        bits == vector(record[arm]) and [bits, sha(payload), sha(log)] == ref,
        "CTL match",
    )
    result = {"queries": sha(payload), "ctl_log": sha(log), "bits": bits}
    for key in ["replace"] if arm == "success" else ["keep", "replace"]:
        xs, us = deepcopy((source[key]["states"], source[key]["inputs"]))
        if arm == "success":
            for u in us:
                u[DEL] = "TRUE"
        else:
            for u in us:
                u.pop(DEL)
            for state in xs:
                state[DEL] = str(key == "replace").upper()
        # Ask SAT to fill in the final job position; all other values are fixed.
        partial = deepcopy(xs)
        del partial[-1]["pc_j2"]
        seed = xml(us, len(us), partial)
        req = folder / (key + ".xml")
        if not audit:
            req.write_bytes(seed)
        need(req.read_bytes() == seed, key)
        run_once(
            folder,
            audit,
            ["NuSMV", "-int"],
            key,
            completion(key).replace(b"all.smv", b"probe.smv"),
        )
        body = (folder / (key + ".log")).read_bytes()
        complete_log(body.decode(), len(xs))
        full = (folder / (key + "-full.xml")).read_bytes()
        pair = frames(full, m, True)
        preserves(frames(seed, m, False), pair)
        need(pair == (xs, us), key)
        result[key] = {
            "trace": sha(full),
            "log": sha(body),
            "states_and_inputs": sha(encode(pair)),
        }
    return result


def main(d, b, audit):
    source = read((d / "results.json").read_bytes())
    need(source == read(Path(__file__).with_name("results.json").read_bytes()), "base")
    ref = read((V / "v322/results.json").read_bytes())
    need(ref["tools"] == tools(b) == TOOLS, "versions")
    [(_, *arms)] = [r for r in ref["rows"] if r[0] == CASE]
    result = {
        a: trial(d, source, b, a, row, audit)
        for a, row in zip(ARMS, arms, strict=True)
        if a != "optional"
    }
    need(tools(b) == TOOLS, "final versions")
    p = d / "arms.json"
    if not audit:
        dump(p, result)
    need(read(p.read_bytes()) == result, "repeat")
    print({k: r["bits"] for k, r in result.items()})


if __name__ == "__main__":
    main(
        Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), "--audit" in sys.argv
    )
