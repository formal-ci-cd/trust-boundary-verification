"""Fixed small YAML trials, with and without the pre-filter input assumption."""

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
import time, resource, sys, argparse, threading
from collections import Counter

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v118"))
from run import trial, inputs, require, read, emit, digest, check_solver

PINS = {
    "present": "a2914f60f2451668d1fbe35dc91f8feff86d57c838ddad39cf9c6043eeece05a",
    "absent": "28351d7e46578235d948e5cc0dd5156cc86acdf16009a34bb84e8e16312b07ed",
    "literal": "838f979745ef5b25b0dc60b4415bed1a2ffa639bf7ba9e8941eb633d0722b5ed",
    "no_literal": "a0f4fff0bdc9f2e73ad6e3b2cadb64fd32182ea3a353846b985b9b7fdb1c5cb4",
}
BUILD = "de5a03ebdf0fd77871ba83aeef291c3494a67eae06f275358ff693cedc291673"


def cases(s, mode):
    data, plan = inputs(s / "stage117", mode)
    prior = s / "stage118" / (mode + ".json")
    require(digest(prior) == PINS[mode] and read(prior) == plan, "cohort")
    for k, r in plan.items():
        f = data[k]
        old = r["opts"]
        base = [x for x in old if x != "--assume-upload-input"]
        artifact = b"actions/upload-artifact@" in f["source.yml"]
        for tag in ["off", "input"] if artifact else ["cache"]:
            opts = base + ["--trace-upload-presence"]
            if tag == "input":
                opts.append("--assume-upload-input")
            yield (
                k + "-" + tag,
                f,
                dict(
                    **(r | {"opts": opts}),
                    prior="input" if "--assume-upload-input" in old else "off",
                    key=k,
                    setting=tag,
                ),
            )


def extra(d):
    raw = read(d / "ctl/answer.json")
    require(
        raw["initial_states_nonempty"]
        and raw["ctl_initial_states_nonempty"]
        and raw["exit_code"] == 0,
        "full",
    )
    props = raw["properties"]

    def reach(q):
        [v] = [row["value"] for row in props if row["expression"] == "AG !" + q]
        require(type(v) is bool, q)
        return not v

    presence = read(d / "pair.smv.map.json").get("upload_presence") or []
    return {
        f"{x['job']}.{x['step']}": dict(
            objects=x["objects"],
            assumed=x["assumed"],
            **{
                a: reach(x[a])
                for a in (
                    "attempted",
                    "available",
                    "empty",
                    "unresolved",
                    "input_empty",
                )
                if x.get(a)
            },
        )
        for x in presence
    }


def main(a):
    check_solver()
    b = a.binary.resolve()
    require(digest(b) == a.build_pin, "compiler")
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    threading.stack_size(4 << 20)
    d = a.out
    bundle = {k: (f, r) for k, f, r in cases(a.archive, a.mode)}
    plan = {k: r for k, (_, r) in bundle.items()}
    table = d / (a.mode + ".json")
    if a.freeze:
        emit(table, plan)
        print(
            a.mode,
            len(plan),
            Counter(r["setting"] for r in plan.values()),
            digest(table),
        )
        return
    require(a.pin == digest(table) and read(table) == plan, "pin")
    target = d / (("pilot-" if a.small else "") + a.mode)
    if not a.audit:
        target.mkdir()

    def one(k):
        f, r = bundle[k]
        p = target / k
        reply = trial(b, p, f, r, a.audit)
        if reply["status"] in ["match", "difference"]:
            sites = extra(p)
            require((r["setting"] == "cache") == (not sites), "sites")
            require(
                all(x["assumed"] == (r["setting"] == "input") for x in sites.values()),
                "setting",
            )
            reply["sites"] = sites
        return reply

    selected = list(bundle)
    if a.small:
        sample = {}
        for k, r in plan.items():
            sample.setdefault(
                (r["setting"], r["section"], r["opaque"], tuple(r["expected"])), k
            )
        selected = list(sample.values())
    rows = {}
    with ThreadPoolExecutor(a.workers) as pool:
        tasks = {pool.submit(one, k): k for k in selected}
        for i, f in enumerate(as_completed(tasks), 1):
            rows[tasks[f]] = f.result()
            if i % 256 == 0:
                print(
                    time.strftime("%X"),
                    i,
                    Counter(r["status"] for r in rows.values()),
                    flush=True,
                )
    emit(target / "rows.json", rows)
    print(a.mode, len(rows), Counter(r["status"] for r in rows.values()), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for key in ["binary", "archive", "out"]:
        p.add_argument(key, type=Path)
    p.add_argument("mode", choices=list(PINS))
    for f in ["small", "audit", "freeze"]:
        p.add_argument("--" + f, action="store_true")
    p.add_argument("--workers", type=int, default=16)
    p.add_argument("--pin")
    p.add_argument("--build-pin", default=BUILD)
    main(p.parse_args())
