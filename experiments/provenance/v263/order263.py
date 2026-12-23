"""Read back a job-based variable order before rechecking each unmodified CTL query."""

import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v261"), str(V / "v216")]
from order216 import rearrange
from solve261 import (
    PIN,
    case,
    design,
    dump,
    encode,
    read,
    require,
    run_process,
    score,
    sha,
)


def order(path, m, audit, skip):
    flags = ["-df"] if skip else []

    def load(label, opts):
        name = path / (label + ".ord")
        req = path / (label + ".cmd")
        log = path / (label + ".log")
        info = path / (label + ".json")
        cmd = ["NuSMV", "-dcx", *flags, *opts, "-int"]
        body = f"read_model -i probe.smv\nflatten_hierarchy\nencode_variables\nwrite_order -o {name.name}\nquit -x\n".encode()
        if not audit:
            req.write_bytes(body)
            dump(info, {"cmd": cmd, **run_process(cmd, path, log, req, 40)})
        obs = read(info.read_bytes())
        require(
            obs["exit"] == 0
            and not obs["timeout"]
            and obs["cmd"] == cmd
            and obs["log"] == sha(log.read_bytes())
            and req.read_bytes() == body,
            label,
        )
        return name.read_text().splitlines()

    bits = load("old", [])
    grouped = rearrange(bits, m)
    dest = path / "byjob.ord"
    if not audit:
        dest.write_text("\n".join(grouped) + "\n")
    options = ["-i", dest.name]
    require(
        load("new", options) == grouped == dest.read_text().splitlines(), "readback"
    )
    return [*flags, *options]


def select(results):
    common = [
        k
        for k, r in results["forward"].items()
        if "answers" in r and "answers" in results["skip"][k]
    ]
    for k, r in results["forward"].items():
        other = results["skip"][k]
        require(r["model"] == other["model"] and r["probe"] == other["probe"], k)
    metrics = {
        tag: (
            sum("unknown" in r for r in rows.values()),
            sum(rows[k]["ms"] for k in common),
        )
        for tag, rows in results.items()
    }
    require(min(metrics.values())[0] < 6, "no completions")
    print("pilot", metrics, flush=True)
    return min(metrics, key=metrics.get)


def main(root, b, end, pilot, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    ref = design()
    require(sha(encode(ref)) == PIN, "input")

    def stamp():
        return {
            "binary": sha(b.read_bytes()),
            "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
        }

    meta = stamp()
    if pilot and not audit:
        root.mkdir()
    dest = root / ("pilot" if pilot else "checked")
    if not audit:
        dest.mkdir()
    if pilot:
        ref = {
            k: r
            for k, r in ref.items()
            if r["args"][0] == r["args"][1] and r["args"][0] in (2, 4, 5)
        }
        require(len(ref) == 6, "pilot")
        modes = ["forward", "skip"]
    else:
        old = read((root / "pilot/results.json").read_bytes())
        require(
            old["meta"] == meta
            and old["pin"] == PIN
            and old["chosen"] == select(old["groups"]),
            "selection",
        )
        modes = [old["chosen"]]
    groups = {t: {} for t in modes}

    def run(k, mode):
        def configure(path, m, audit):
            return order(path, m, audit, mode == "skip"), 120 if pilot else 240

        r = case(dest / (k + mode), b, ref[k], end, audit, setup_order=configure)
        r["order"] = sha((dest / (k + mode) / "byjob.ord").read_bytes())
        return r

    with ThreadPoolExecutor(12) as pool:
        futures = {pool.submit(run, k, t): (k, t) for k in ref for t in modes}
        for f in as_completed(futures):
            k, t = futures[f]
            r = groups[t][k] = f.result()
            if not audit:
                print(k, t, r.get("ms"), r.get("unknown", "ok"), flush=True)
    for rows in groups.values():
        score({"pin": PIN, "rows": rows}, ref)
        require(
            all(
                r["answers"] == ref[k]["expected"]
                for k, r in rows.items()
                if "answers" in r
            ),
            "changed judgement",
        )
    s = select(groups) if pilot else modes[0]
    report = {"pin": PIN, "meta": meta, "chosen": s, "groups": groups}
    p = dest / "results.json"
    if not audit:
        dump(p, report)
    require(read(p.read_bytes()) == report and meta == stamp(), "results")
    print("chosen", s, flush=True)


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]).resolve(),
        int(sys.argv[3]),
        "--pilot" in sys.argv,
        "--audit" in sys.argv,
    )
