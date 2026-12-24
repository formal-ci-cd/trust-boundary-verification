"""Compare a restricted auxiliary barrier with the complete synthetic controls."""

import resource
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path

from barrier328 import BARRIER, project, queries, require

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v316"), str(V / "v312")]
from expect312 import KEYS, expected
from scale316 import (
    NAME,
    PIN,
    dump,
    files,
    frozen,
    order,
    parse,
    prepare,
    read,
    registry,
    run_process,
    sha,
)


def paired():
    spec = {}
    for n in (2, 4, 7):
        for chain in (False, True):
            for kind in ("K", "R"):
                args = (n, chain, kind)
                y = files(*args)
                key = f"{n:02d}-" + ("chain" if chain else "wide") + "-" + kind
                spec[key] = {"args": args, "hashes": {k: sha(v) for k, v in y.items()}}
    return spec


def select(kind):
    values = expected("RA" + kind, "failure")[3]
    return {
        "no_denied_artifact_restored": True,
        **{
            f"no_denied_outcome_{phase}{s}": values[j * 13 + i] == "1"
            for j, phase in enumerate(("saved", "sent"))
            for i, s in enumerate(KEYS)
        },
    }


def exercise(m, cfg, model, props):
    # Invalid documents are only passed to the classifier, never to a solver.
    count = 0
    for mode in (
        "cancel",
        "failure",
        "extra",
        "shared",
        "wrong-name",
        "conditional",
        "cycle",
        "target",
        "receiver",
        "cross",
        "reachable",
        "not-waiting",
        "owner",
        "pattern",
    ):
        a, u, y, p = deepcopy(m), dict(cfg), model, dict(props)
        js = a["ir"]["jobs"]
        source, helper, reader = js[0], js[1], js[-1]
        upload = helper["steps"][1]["operations"][0]
        if mode == "cancel":
            u["disable_cancel_input"] = False
        if mode == "failure":
            u["operation_outcome"] = False
        if mode == "extra":
            u["extra"] = True
        if mode == "shared":
            upload["name"] = a["objects"][0]["name"]
        if mode == "wrong-name":
            upload["paths"] = ["/workspace/different"]
        if mode == "conditional":
            helper["condition"] = "false"
        if mode == "cycle":
            helper["needs"] = [helper["id"]]
        if mode == "target":
            p["no_untrusted_saved"] = "AG !untrusted_saved"
        if mode == "receiver":
            reader["steps"][0]["operations"][0]["collection"] = {}
        if mode == "cross":
            source["needs"] = [helper["id"]]
        if mode == "reachable":
            y = y.replace(
                b"  denied_outcome_no := ", b"  denied_outcome_no := (pc_j1 = s0) | "
            )
        if mode == "not-waiting":
            y = y.replace(b"INIT fork_r0 = TRUE", b"INIT pc_j1 = s1")
        if mode == "owner":
            helper["steps"][0]["operations"][0]["kind"] = "Opaque"
        if mode == "pattern":
            upload["name"] = "*"
        try:
            project(a, u, y, p)
        except ValueError:
            count += 1
        else:
            raise ValueError(mode)
    return count


def run(path, smv, props, want, mapping, cap, audit):
    if not audit:
        path.mkdir()
        (path / "probe.smv").write_bytes(smv)
    require((path / "probe.smv").read_bytes() == smv, "probe")
    opts = order(path, mapping, audit, False)
    cmd = ["NuSMV", "-ctt", "-dcx", *opts, "probe.smv"]
    log = path / "solver.log"
    if not audit:
        dump(
            path / "call.json", {"args": cmd, **run_process(cmd, path, log, limit=cap)}
        )
    rec = read((path / "call.json").read_bytes())
    require(rec["args"] == cmd and rec["log"] == sha(log.read_bytes()), "solver")
    if rec["timeout"] or rec["exit"]:
        return {**rec, "unknown": "timeout" if rec["timeout"] else "exit"}
    answers, _ = parse(log.read_text(), {"properties": props})
    checks = {k: int(answers[k]) for k in sorted(props)}
    return {
        **rec,
        "model": sha(smv),
        "answers": checks,
        "errors": [k for k, v in checks.items() if v != want[k]],
    }


def one(d, base, b, audit, key, row):
    reduced_only = base is not None
    path = d / key
    source = (base / key) if reduced_only else path
    if reduced_only and not audit:
        path.mkdir()
    info = prepare(source, b, row, audit or reduced_only)
    m = read((source / "pair.smv.map.json").read_bytes())
    model = (source / "pair.smv").read_bytes()
    cfg = read((source / "settings.json").read_bytes())
    allowed = queries(m)
    props = {NAME: allowed[NAME]} if reduced_only else allowed
    want = select(row["args"][-1])
    t = time.monotonic()
    full, reduced, stats = project(m, cfg, model, props)
    delta = round(1000 * (time.monotonic() - t), 3)
    if reduced_only:
        require(sha(full) == info["probe"], "changed full query")
    if not audit:
        dump(
            path / "projection.json",
            {"ms": delta, "source": sha(full), "reduced": sha(reduced)},
        )
    prep = read((path / "projection.json").read_bytes())
    require(
        prep["source"] == sha(full) and prep["reduced"] == sha(reduced), "projection"
    )
    o = {**stats, **prep}
    if not reduced_only:
        o["refused"] = exercise(m, cfg, model, props)
        o["full"] = run(path / "raw", full, props, want, m, 900, audit)
    m["variables"][BARRIER] = {"kind": "VAR", "domain": "boolean"}
    o["compact"] = run(path / "compact", reduced, props, want, m, 900, audit)
    print(
        key,
        o["before"],
        o["after"],
        o["compact"]["elapsed_ms"],
        o["compact"].get("errors", "unknown"),
        flush=True,
    )
    return o


def assess(out, large):
    ref = registry() if large else paired()
    require(
        ref.keys() == out["rows"].keys() and sha(frozen(ref)) == out["pin"], "registry"
    )
    for k, v in out["rows"].items():
        wanted = select(ref[k]["args"][-1])
        if large:
            wanted = {NAME: wanted[NAME]}
        else:
            require(v["refused"] == 14 and v["full"].get("answers") == wanted, k)
        require(v["compact"].get("answers") == wanted, k)


def main(d, b, base, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    ref = registry() if base else paired()
    if base:
        require(sha(frozen(ref)) == PIN, "v316")

    def stamp():
        return [sha(t.read_bytes()) for t in (b, Path(shutil.which("NuSMV")))]

    tools = stamp()
    if not audit:
        d.mkdir()
    with ThreadPoolExecutor(5) as pool:
        jobs = {k: pool.submit(one, d, base, b, audit, k, r) for k, r in ref.items()}
        rows = {k: j.result() for k, j in jobs.items()}
    require(tools == stamp(), "tools")
    result = {"pin": sha(frozen(ref)), "tools": tools, "rows": rows}
    if not audit:
        dump(d / "results.json", result)
    require(result == read((d / "results.json").read_bytes()), "archive")
    assess(result, base is not None)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        print(sha(frozen(paired())))
    else:
        args = [x for x in sys.argv[1:] if x != "--audit"]
        paths = [Path(x).resolve() for x in args]
        main(
            paths[0],
            paths[1],
            paths[2] if len(paths) > 2 else None,
            "--audit" in sys.argv,
        )
