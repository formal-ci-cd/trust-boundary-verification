"""Direction-only comparisons. Use the exact same three synthetic query windows."""

import argparse
import shutil
import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v38"))
from free import (
    TERMS,
    assess,
    digest,
    named,
    read,
    recipes,
    require,
    totals,
    window,
    write,
)

METHODS = ["forward", "forward-backward"]


def trial(a, phase, k, mode, answer):
    src = a.src / "first" / k / "free" / "backward"
    base = a.src / "sources" / k / "free" / "model.smv"
    old = read(src / "row.json")
    terms = old["terms"]
    require(
        assess.verify_direct(src, base, terms, True) == answer["answers"], "old result"
    )
    require(digest(src / "commands") == a.pins[k]["backward/commands"], "commands")
    reference = (src / "commands").read_text()
    recipes.parse(reference, TERMS, 0, False)
    require(reference.count("check_invar -s backward ") == 3, "checks")
    fresh = reference.replace("check_invar -s backward ", f"check_invar -s {mode} ")
    raw = (src / "q.smv").read_bytes()
    require(digest(src / "q.smv") == answer["model"], "source")
    dst = a.dst / phase / k / mode
    limit = 60 if phase == "initial" else 720
    cmd = dst / "commands"
    model = dst / "q.smv"
    log = dst / "result.log"
    if not a.audit:
        dst.mkdir(parents=True)
        model.write_bytes(raw)
        cmd.write_text(fresh)
    require(model.read_bytes() == raw and cmd.read_text() == fresh, "replay")
    if phase == "long":
        init = a.dst / "initial" / k / mode
        require(
            all(digest(dst / p) == digest(init / p) for p in ["commands", "q.smv"]),
            "changed",
        )
    if not a.audit:
        out = named.run_process(["NuSMV", "-int"], dst, log, cmd, limit)
        result = named.decode(
            log.read_text(errors="replace"), TERMS, out["exit"] or out["timeout"]
        )
        out.update(
            answers=result,
            terms=terms,
            base=digest(base),
            commands=digest(cmd),
            model=digest(model),
        )
        write(dst / "row.json", out)
    data = read(dst / "row.json")
    got = assess.verify_direct(dst, base, terms, True)
    want = {
        "initial": "reach",
        "both": "reach",
        "single": "reach" if k.startswith("per-") else "unreachable",
    }
    if data["timeout"]:
        require(
            data["elapsed_ms"] >= limit * 1000 - 20
            and set(got.values()) == {"unknown"},
            "timeout",
        )
    status = (
        "timeout"
        if data["timeout"]
        else "error"
        if data["exit"]
        else "unknown"
        if "unknown" in got.values()
        else "match"
        if got == want
        else "different"
    )
    observed = {
        f: data[f]
        for f in (
            "log",
            "exit",
            "model",
            "commands",
            "cpu_ms",
            "elapsed_ms",
            "rss_bytes",
            "answers",
        )
    }
    observed.update(status=status, stage=window(dst))
    print(phase, k, mode, status, observed["stage"], observed["elapsed_ms"], flush=True)
    return observed


def main(a):
    a.pins = read(V / "v34/model-pins.json")
    base = read(a.src / "results.json")
    solver = digest(Path(shutil.which("NuSMV")))
    require(solver == base["solver"], "solver")
    if not a.audit:
        a.dst.mkdir()
    keys = sorted(a.pins, key=lambda k: (int(k.rsplit("-", 1)[1]), k))
    require(len(keys) == 24, "inputs")
    observed = {}
    for i, k in enumerate(keys):
        reference = base["records"][f"first/{k}/free/backward"]
        for mode in METHODS if not i % 2 else reversed(METHODS):
            observed[f"initial/{k}/{mode}"] = trial(a, "initial", k, mode, reference)
    for k in keys:
        reference = base["records"][f"first/{k}/free/backward"]
        for mode in METHODS:
            if (
                reference["status"]
                == observed[f"initial/{k}/{mode}"]["status"]
                == "timeout"
            ):
                observed[f"long/{k}/{mode}"] = trial(a, "long", k, mode, reference)
    result = {
        "solver": solver,
        "source_summary": digest(a.src / "results.json"),
        "records": observed,
    }
    for phase in ["initial", "long"]:
        for mode in METHODS:
            group = [
                r
                for label, r in observed.items()
                if label.startswith(phase + "/") and label.endswith("/" + mode)
            ]
            result[phase + "/" + mode] = totals(group)
    if not a.audit:
        write(a.dst / "results.json", result)
    require(read(a.dst / "results.json") == result, "aggregate")
    print("verified", len(observed))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("src", type=Path)
    p.add_argument("dst", type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
