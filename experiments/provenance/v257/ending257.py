"""Certify a smaller terminal predicate, then compare matched CTL decisions."""

import re
import resource
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v250"))
from scale import (
    PIN,
    PROPS,
    build,
    design,
    encode,
    read,
    record,
    require,
    run_process,
    sha,
)

TERM = "v257_invariant"
LIMIT = 3900
PROOF_CMD = f'read_model -i queries.smv\ngo_bmc\ncheck_invar_bmc -a classic -p "{TERM}"\nquit -x\n'.encode()


def proved(log):
    if re.search(
        r"\b(error|aborting|undefined|fatal|unknown command)\b", log, re.IGNORECASE
    ):
        return False
    rows = [
        s.partition("-- ")[2].strip()
        for s in log.splitlines()
        if "-- invariant " in s or "-- cannot prove" in s
    ]
    return len(rows) == 1 and bool(
        re.fullmatch("invariant " + TERM + r"\s+is true", rows[0])
    )


def instance(d, ref, old, b, audit):
    info, _ = build(d, b, ref, audit)
    require(
        info["model"] == old["model"]
        and all(v["answer"] is ref["expected"][n] for n, v in old["checks"].items()),
        "original",
    )
    m = read((d / "pair.smv.map.json").read_bytes())
    raw = (d / "pair.smv").read_text()
    head, sep, tail = raw.partition("CTLSPEC NAME ")
    require(
        sep
        and "v257_" not in raw
        and all(s.startswith(sep) for s in (sep + tail).splitlines()),
        "shape",
    )
    jobs = m["ir"]["jobs"]
    src, dst = ([i for i, j in enumerate(jobs) if j["run"] == u] for u in [0, 1])
    require(len(src) + 2 == len(jobs) and len(dst) == 2, "jobs")

    def finished(ids):
        return " & ".join(
            f"(pc_j{i} in {{done,failed,skipped,cancelled}})" for i in ids
        )

    defs = {"sources": finished(src), "readers": finished(dst)}
    criteria = [f"(pc_j{i} != waiting -> v257_sources)" for i in dst]
    claims = {"early": "AG !(denied_artifact_restored & !denied_outcome_end)"}
    for tag, prefix, h in [
        ("branch", "denied", "denied_artifact_restored"),
        ("aggregate", "pr", "pr_object_restored"),
    ]:
        v = prefix + "_outcome_"
        criteria.append(f"({v}end <-> v257_readers)")
        original = m["properties"][PROPS[tag]]
        require(f"CTLSPEC NAME {PROPS[tag]} := {original};" in raw, "property")
        reduced = original
        for suffix, bit in [("yes", h), ("no", "!" + h)]:
            key = v + suffix
            defs[key] = "v257_readers & " + bit
            criteria.append(f"({key} <-> v257_{key})")
            require(reduced.count(key) == 1, "single substitution")
            reduced = reduced.replace(key, "v257_" + key)
        claims[tag + "_original"] = original
        claims[tag + "_reduced"] = reduced
    definitions = "DEFINE\n" + "".join(
        f"  v257_{k} := ({v});\n" for k, v in defs.items()
    )
    proof = head + definitions + f"  {TERM} := (" + " & ".join(criteria) + ");\n"
    outcome = invoke(d, "proof", proof, ["NuSMV", "-int"], 120, audit, PROOF_CMD)
    outcome.update(proved=False, source=info["model"])
    if not outcome["timeout"] and outcome["exit"] == 0:
        outcome["proved"] = proved((d / "proof.log").read_text())
    return outcome, {
        k: (
            head
            + (definitions if k.endswith("_reduced") else "")
            + "\nCTLSPEC FALSE;\nCTLSPEC "
            + expr
            + ";\n",
            expr,
        )
        for k, expr in claims.items()
        if not k.endswith("_reduced") or outcome["proved"]
    }


def invoke(d, tag, text, args, limit, audit, stdin=None):
    path = d / ("queries.smv" if stdin else tag + ".smv")
    cmd = d / "proof.cmd"
    log = d / (tag + ".log")
    meta = d / (tag + ".json")
    if not audit:
        path.write_text(text)
        if stdin:
            cmd.write_bytes(stdin)
        require(limit > 0, "deadline")
        record(
            meta,
            {
                "args": args,
                "limit": limit,
                "input": sha(path.read_bytes()),
                **run_process(args, d, log, cmd if stdin else None, limit),
            },
            False,
        )
    r = read(meta.read_bytes())
    require(
        path.read_bytes() == text.encode()
        and (not stdin or cmd.read_bytes() == stdin)
        and r["args"] == args
        and r["input"] == sha(path.read_bytes())
        and r["log"] == sha(log.read_bytes())
        and 0 < r["limit"] <= limit,
        "stamp",
    )
    return r


def solve(d, tag, desc, end, audit):
    text, expression = desc
    limit = LIMIT if audit else min(LIMIT, int(end - time.time() - 40))
    args = ["NuSMV", "-dynamic", "-dcx", "-coi", tag + ".smv"]
    r = invoke(d, tag, text, args, limit, audit)
    r.update(answer=None, expression=expression)
    if r["exit"] or r["timeout"]:
        return r
    log = (d / (tag + ".log")).read_text(errors="replace")
    if re.search(
        r"\b(error|aborting|undefined|fatal|unknown command)\b", log, re.IGNORECASE
    ):
        return r
    answers = re.findall(
        r"^-- specification (.+?)\s+is (true|false)\s*$", log, re.MULTILINE
    )
    for flag in ("true", "false"):
        if (
            sorted(answers) == sorted([("FALSE", "false"), (expression, flag)])
            and log.count("-- specification ") == 2
        ):
            r["answer"] = flag == "false"
    return r


def main(d, b, end, audit, pilot):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    ref = design()
    root = V / "v250"
    old = read((root / "results.json").read_bytes())
    require(sha(encode(ref)) == PIN and ref.keys() == old.keys(), "panel")
    if pilot:
        ref = {k: r for k, r in ref.items() if k.startswith("03-")}
    if not audit:
        d.mkdir()

    def stamp():
        return {
            "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
            "binary": sha(b.read_bytes()),
            "pin": PIN,
        }

    meta = stamp()
    require(
        meta["solver"] == read((root / "meta.json").read_bytes())["solver"], "solver"
    )
    rows = {}
    tasks = {}
    for k in sorted(ref, reverse=True):
        proof, probes = instance(d / k, ref[k], old[k], b, audit)
        rows[k] = {"proof": proof, "answers": {}}
        for tag, p in probes.items():
            tasks[k, tag] = p
    print(
        "proofs",
        sum(x["proof"]["proved"] for x in rows.values()),
        "/",
        len(ref),
        flush=True,
    )
    with ThreadPoolExecutor(28) as pool:
        calls = {
            pool.submit(solve, d / k, t, v, end, audit): (k, t)
            for (k, t), v in tasks.items()
        }
        for job in as_completed(calls):
            k, t = calls[job]
            r = rows[k]["answers"][t] = job.result()
            if not audit:
                print(k, t, r["answer"], r["elapsed_ms"], flush=True)
    require(meta == stamp(), "executables")
    record(d / "results.json", {"meta": meta, "rows": rows}, audit)
    count = sum(
        r["answer"] is (True if t == "early" else ref[k]["expected"][t.split("_")[0]])
        for k, o in rows.items()
        for t, r in o["answers"].items()
    )
    print("matched", count, "/", len(tasks), flush=True)
    if pilot:
        require(count == len(tasks) == 10, "pilot")


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]).resolve(),
        int(sys.argv[3]),
        "--audit" in sys.argv,
        "--pilot" in sys.argv,
    )
