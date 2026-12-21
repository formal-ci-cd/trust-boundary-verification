"""Unreduced CTL checks with passive history monitors. Frozen inert workflows only."""

from pathlib import Path
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import argparse, sys, re, time, resource, threading

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v131"), str(V / "v109")]
from score131 import PINS, read, emit, digest, require
from rerun131 import cases, check_solver
from run import build, NAMES
from prior import instrument
import named

BUILD = "25c12031fd6440ff525fa0e52ffad45d88522d58abc3ea4133d18dedf02c7a37"


def augmented(m, meta):
    body, terms = instrument(m, meta)
    terms.update({k: k for k in NAMES})
    require(
        "aux135_" not in body
        and not any("SPEC " in x for x in body.splitlines() if not x.startswith("--")),
        "fresh",
    )
    code = body + "\nDEFINE\n"
    for k, v in terms.items():
        code += "  aux135_" + k + " := " + v + ";\n"
    for k in terms:
        code += "CTLSPEC AG !aux135_" + k + ";\n"
    return code + "INVARSPEC FALSE;\n", list(terms)


def inspect_log(d, smv, keys, audit):
    model = d / "history.smv"
    log = d / "history.log"
    info = d / "record.json"
    args = ["NuSMV", "-dynamic", "-ctt", "-dcx", model.name]
    if not audit:
        with model.open("x") as f:
            f.write(smv)
        result = named.run_process(args, d, log, None, 210)
        emit(info, dict(**result, args=args, model=digest(model)))
    r = read(info)
    require(
        r["args"] == args
        and model.read_text() == smv
        and r["model"] == digest(model)
        and r["log"] == digest(log),
        "archive",
    )
    text = log.read_text(errors="replace")
    base = dict(log=r["log"], ms=r["elapsed_ms"], rss=r["rss_bytes"], model=r["model"])
    if r["exit"] or r["timeout"]:
        return dict(**base, status="timeout" if r["timeout"] else "error")
    found = re.findall(
        r"^-- specification AG !aux135_(\w+)\s+is (true|false)\s*$", text, re.M
    )
    if (
        len(found) != len(keys)
        or set(k for k, v in found) != set(keys)
        or text.count("-- specification ") != len(keys)
        or text.count("-- invariant FALSE  is false") != 1
        or "No deadlock state exists" not in text
        or re.search("not total|syntax error|type error|aborting|fatal", text, re.I)
    ):
        return dict(**base, status="unconfirmed")
    return dict(
        **base,
        status="ok",
        answers={k: "reach" if v == "false" else "unreachable" for k, v in found},
    )


def main(a):
    b = a.binary.resolve()
    require(digest(b) == a.build_pin, "binary")
    check_solver()
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    threading.stack_size(4 << 20)
    src = a.archive / "stage131"
    out = a.out / ("pilot" if a.small else a.mode)
    if not a.audit:
        out.mkdir()
    plan = src / (a.mode + ".json")
    require(digest(plan) == PINS[a.mode], "cohort")
    plans = read(plan)
    data = {k: (f, r) for k, f, r in cases(a.archive, a.mode)}
    require({k: r for k, (_, r) in data.items()} == plans, "regenerated")
    keys = list(plans)
    if a.small:
        chosen = {}
        for k, r in plans.items():
            chosen.setdefault(
                (r["section"], r["opaque"], r["setting"], tuple(r["expected"])), k
            )
        keys = list(chosen.values())

    def test(k):
        d = out / k
        f, r = data[k]
        args = [*r["opts"], "--trace-pr-placement", "stages"]
        meta = build(b, d, f, a.audit, args)
        require(isinstance(meta, dict), "compiler")
        prior = src / (("pilot-" if a.small else "") + a.mode) / k
        ids = {n: digest(d / n) for n in ("pair.smv", "pair.smv.map.json")}
        row = dict(
            identical=all(sha == digest(prior / n) for n, sha in ids.items()), ids=ids
        )
        if r["setting"] == "off" or a.mode != "present":
            return row
        code, terms = augmented(d / "pair.smv", meta)
        proof = inspect_log(d, code, terms, a.audit)
        if proof["status"] == "ok":
            result = proof["answers"]
            proof["valid"] = (
                result["initial"] == "reach"
                and all(
                    result[x] == "unreachable"
                    for x in ["missing", "unlinked", "wrong_right"]
                )
                and result["placed"] == result[NAMES[2]]
                and result["write"] == result[NAMES[3]]
            )
        return dict(**row, proof=proof)

    got = {}
    with ThreadPoolExecutor(a.workers) as pool:
        tasks = {pool.submit(test, k): k for k in keys}
        for i, t in enumerate(as_completed(tasks), 1):
            got[tasks[t]] = t.result()
            if i % 256 == 0:
                print(
                    time.strftime("%X"),
                    i,
                    Counter(x.get("proof", {}).get("status") for x in got.values()),
                    flush=True,
                )
    emit(out / "rows.json", got)
    print(
        a.mode,
        len(got),
        Counter(
            (
                x["identical"],
                x.get("proof", {}).get("status"),
                x.get("proof", {}).get("valid"),
            )
            for x in got.values()
        ),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("binary", "archive", "out"):
        p.add_argument(k, type=Path)
    p.add_argument("mode", choices=list(PINS))
    p.add_argument("--audit", action="store_true")
    p.add_argument("--small", action="store_true")
    p.add_argument("--workers", type=int, default=12)
    p.add_argument("--build-pin", default=BUILD)
    main(p.parse_args())
