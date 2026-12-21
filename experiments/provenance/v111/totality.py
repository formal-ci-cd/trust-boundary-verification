"""Sufficient totality checks on a fixed, generated SMV grammar. No safety query on the reduction."""

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
import sys, re, resource, threading, time, argparse

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v107"))
from phases import read, emit, require, digest, check_solver, named


def reduce_model(text, jobs=4):
    parts = text.splitlines()
    require(
        [v for v in parts if v.startswith("MODULE ")] == ["MODULE main"],
        "single module",
    )
    require(
        all(
            not v
            or v.startswith(
                (
                    " ",
                    "--",
                    "MODULE main",
                    "CONSTANTS ",
                    "FROZENVAR",
                    "IVAR",
                    "VAR",
                    "DEFINE",
                    "INIT ",
                    "TRANS ",
                    "ASSIGN",
                    "CTLSPEC ",
                )
            )
            for v in parts
        ),
        "format",
    )
    require(
        not re.search(r"(?m)^\s*(?:INVAR|FAIRNESS|JUSTICE|COMPASSION|ISA)\b", text),
        "unexpected constraint",
    )
    iv, st, de, ass = [
        parts.index(name) for name in ["IVAR", "VAR", "DEFINE", "ASSIGN"]
    ]
    require(iv < st < de < ass, "layout")
    require(jobs in (2, 4), "unsupported job count")
    controls = [f"  actor : 0..{jobs};", f"  cancel_job : 0..{jobs};"]
    require(parts[iv + 1 : iv + 3] == controls and st > iv + 3, "idle values")
    states = set()
    for l in parts[st + 1 : de]:
        name, typ = l.strip().split(" : ")
        require(
            re.fullmatch(r"\w+", name) and name not in states and typ.endswith(";"),
            "state var",
        )
        states.add(name)
    init = re.findall(r"^  init\((\w+)\) := [^;\n]+;$", text, re.M)
    update = re.findall(r"^  next\((\w+)\) := ", text, re.M)
    require(
        len(init) == len(update) == len(states) and set(init) == set(update) == states,
        "all vars",
    )
    body = []
    for i, line in enumerate(parts):
        if line.startswith(("INIT ", "  init(", "CTLSPEC ")) or i in (iv + 1, iv + 2):
            continue
        body.append(line)
        if i == de:
            body.extend(["  actor := 0;", "  cancel_job := 0;"])
    smv = "\n".join(body) + "\n"
    require(
        not re.search(r"\bINIT\b|\binit\(|\bCTLSPEC\b", smv), "arbitrary starting state"
    )
    require(
        [v for v in parts if v.startswith("TRANS ")]
        == [v for v in body if v.startswith("TRANS ")],
        "transition constraints",
    )
    require(smv.count("  next(") == len(states), "preserved")
    return smv, len(states)


def check(d, model, audit):
    path = d / "idle.smv"
    recipe = "read_model -i idle.smv\ngo\necho START_TOTALITY\ncheck_fsm\necho END_TOTALITY\nquit -x\n"
    script = d / "commands"
    log = d / "nusmv.log"
    args = ["NuSMV", "-dynamic", "-int"]
    if not audit:
        d.mkdir()
        path.write_text(model)
        script.write_text(recipe)
        r = named.run_process(args, d, log, script, 180)
        emit(
            d / "run.json",
            dict(smv=digest(path), args=args, commands=digest(script), **r),
        )
    r = read(d / "run.json")
    require(
        r["args"] == args
        and path.read_text() == model
        and digest(path) == r["smv"]
        and script.read_text() == recipe
        and digest(script) == r["commands"]
        and digest(log) == r["log"],
        "record",
    )
    raw = log.read_text(errors="replace")
    status = "unknown"
    if (
        not r["exit"]
        and not r["timeout"]
        and raw.count("START_TOTALITY") == raw.count("END_TOTALITY") == 1
        and not re.search(
            r"(?im)\b(?:syntax error|aborting|undefined|fatal|type error|unknown command)\b",
            raw,
        )
    ):
        body = raw.split("START_TOTALITY")[1].split("END_TOTALITY")[0]
        if "No deadlock state exists" in body and "not total" not in body:
            status = "total"
        if (
            "not total" in body
            and "pc_j0 = done" in body
            and "No deadlock state exists" not in body
        ):
            status = "blocked"
    return dict(status=status, log=r["log"], ms=r["elapsed_ms"], model=r["smv"])


def main(a):
    check_solver()
    threading.stack_size(4 << 20)
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    s = a.source / "models"
    require(
        digest(s / "rows.json")
        == "57b39d94f7faa55c904fe0662c6fa82b3d27adfad0b9907bd3c423e7af029a84",
        "sample",
    )
    records = read(s / "rows.json")
    keys = ["c000", "c094"] if a.small else list(records)
    d = a.root / ("pilot" if a.small else "grid")
    if not a.audit:
        d.mkdir()

    def run(k):
        m = s / k / "pair.smv"
        require(digest(m) == records[k]["model"], "SMV")
        code, n = reduce_model(m.read_text())
        normal = check(d / (k + "-idle"), code, a.audit)
        bad = check(d / (k + "-blocked"), code + "TRANS pc_j0 != done\n", a.audit)
        return dict(n=n, idle=normal, negative=bad)

    rows = {}
    with ThreadPoolExecutor(16) as pool:
        tasks = {pool.submit(run, k): k for k in keys}
        for i, f in enumerate(as_completed(tasks), 1):
            rows[tasks[f]] = f.result()
            if i % 8 == 0:
                print(time.strftime("%X"), i, flush=True)
    emit(d / "rows.json", rows)
    print(
        Counter((r["idle"]["status"], r["negative"]["status"]) for r in rows.values())
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("source", "root"):
        p.add_argument(k, type=Path)
    for k in ("small", "audit"):
        p.add_argument("--" + k, action="store_true")
    main(p.parse_args())
