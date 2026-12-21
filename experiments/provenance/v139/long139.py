"""Repeat the fixed 12-model panel. Timeouts stay unknown; the second arm has its own log."""

from pathlib import Path
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import sys, threading, resource, argparse, time, re

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v126"))
from compare126 import inputs, digest, emit, require, read, ctl, check_solver, BINARY
from trial121 import design99
from joint import named

LIMIT = 16800


def decode_primary(text):
    """Accept an interactive prompt prefix but reject missing windows or stray answers."""
    tags = re.findall(r"(?:BEGIN|END)139_\w+", text)
    expected = [
        prefix + phase
        for phase in ("load", "go", "total", "primary")
        for prefix in ("BEGIN139_", "END139_")
    ]
    if tags != expected or re.search(
        r"syntax error|aborting|type error|fatal|not total|unknown command|undefined",
        text,
        re.I,
    ):
        return "unknown"
    total = text.split("BEGIN139_total")[1].split("END139_total")[0]
    primary = text.split("BEGIN139_primary")[1].split("END139_primary")[0]
    if (
        total.count("No deadlock state exists") != 1
        or text.count("-- specification ") != 1
    ):
        return "unknown"
    answers = re.findall(
        r"^(?:NuSMV > )*-- specification AG !pr_placement[ \t]+is (true|false)[ \t]*$",
        primary,
        re.M,
    )
    if answers == ["true"]:
        return "unreachable"
    if answers == ["false"]:
        return "reach"
    return "unknown"


def phase(m, d, audit):
    cmd = ["NuSMV", "-dynamic", "-int"]
    parts = {
        "load": "read_model -i " + str(m.resolve()),
        "go": "go",
        "total": "check_fsm",
        "primary": 'check_ctlspec -p "AG !pr_placement"',
    }
    recipe = (
        "".join(f"echo BEGIN139_{k}\n{v}\necho END139_{k}\n" for k, v in parts.items())
        + "quit -x\n"
    )
    file = d / "commands"
    log = d / "nusmv.log"
    if not audit:
        d.mkdir()
        file.write_text(recipe)
        info = named.run_process(cmd, d, log, file, LIMIT)
        emit(
            d / "record.json",
            dict(**info, cmd=cmd, model=digest(m), script=digest(file), limit=LIMIT),
        )
    r = read(d / "record.json")
    require(
        r["cmd"] == cmd
        and r["limit"] == LIMIT
        and r["script"] == digest(file)
        and file.read_text() == recipe
        and r["log"] == digest(log)
        and r["model"] == digest(m),
        "artifacts",
    )
    text = log.read_text(errors="replace")
    markers = re.findall(r"(BEGIN139_\w+|END139_\w+)", text)
    expected = [label + k for k in parts for label in ("BEGIN139_", "END139_")]
    require(markers == expected[: len(markers)], "order")
    status = "timeout" if r["timeout"] else "unknown"
    ans = "unknown"
    if not r["timeout"] and not r["exit"] and markers == expected:
        ans = decode_primary(text)
        if ans != "unknown":
            status = "completed"
    return dict(
        status=status,
        answer=ans,
        last=markers[-1] if markers else None,
        ms=r["elapsed_ms"],
        rss=r["rss_bytes"],
        log=r["log"],
    )


def main(a):
    check_solver()
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    threading.stack_size(4 << 20)
    b = a.binary.resolve()
    require(digest(b) == BINARY, "compiler")
    plan, models = inputs(a.source, "four")
    sample = {k: x for k, (_, x) in design99() if len(set(x["store"] + x["take"])) == 1}
    require(len(sample) == 12, "panel")
    tasks = [
        (k, m)
        for k, x in sample.items()
        for m in ("ctl", "phase")
        if m == "ctl" or x["index"] == 0
    ]
    require(len(tasks) == 18, "arms")

    def one(k, method):
        d = a.out / (k + "-" + method)
        m = models / k / "pair.smv"
        raw = ctl(b, m, d, a.audit, LIMIT) if method == "ctl" else phase(m, d, a.audit)
        return dict(
            **raw,
            shape=sample[k]["sizes"],
            arm=method,
            model=digest(m),
            expected=plan[k]["expected"],
        )

    rows = {}
    with ThreadPoolExecutor(len(tasks)) as pool:
        running = {pool.submit(one, k, m): k + "-" + m for k, m in tasks}
        for t in as_completed(running):
            key = running[t]
            rows[key] = t.result()
            print(time.strftime("%X"), key, rows[key]["status"], flush=True)
    emit(a.out / "rows.json", rows)
    print(Counter((v["arm"], v["status"]) for v in rows.values()))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for n in ("binary", "source", "out"):
        p.add_argument(n, type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
