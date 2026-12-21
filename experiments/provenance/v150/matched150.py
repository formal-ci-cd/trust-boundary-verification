"""Same predicate, same interactive NuSMV, two commands by two reduction settings."""

import argparse, sys, time, re, resource, threading, itertools
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v126"))
from compare126 import check_solver, inputs, require, digest, emit, read
from joint import named
from trial121 import design99

LIMIT = 6000


def assess(text, rec, method):
    token = "BEGIN139_primary"
    end = "END139_primary"
    tags = re.findall(r"(?:BEGIN|END)139_\w+", text)
    wanted = [
        p + s for s in ("load", "go", "primary") for p in ("BEGIN139_", "END139_")
    ]
    answer = "unknown"
    status = "timeout" if rec["timeout"] else "unknown"
    if (
        not rec["timeout"]
        and not rec["exit"]
        and tags == wanted
        and not re.search(
            "syntax error|type error|fatal|aborting|unknown command|undefined symbol",
            text,
            re.I,
        )
    ):
        window = text.split(token)[1].split(end)[0]
        prefix = "specification AG" if method == "ctl" else "invariant"
        values = re.findall(
            r"^(?:NuSMV > )*-- "
            + prefix
            + r" !pr_placement[ \t]+is (true|false)[ \t]*$",
            window,
            re.M,
        )
        if (
            len(values) == 1
            and text.count("-- specification ") + text.count("-- invariant ") == 1
        ):
            status = "complete"
            answer = "reach" if values == ["false"] else "unreachable"
    return dict(status=status, answer=answer, last=tags[-1] if tags else None)


def main(a):
    check_solver()
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    threading.stack_size(4 << 20)
    plan, roots = inputs(a.base / "stage121", "four")
    ref = a.base / "stage121/four-check/rows.json"
    pos = a.base / "stage129/rows.json"
    require(
        digest(ref) == read(V / "v142/base.json")["four"]["records"]
        and digest(pos) == read(V / "v129/summary.json")["records"],
        "trials",
    )
    prior = read(ref)
    total = read(pos)
    keys = [
        k
        for k, (_, x) in design99()
        if len(set(x["store"] + x["take"])) == 1 and x["index"] == 0
    ]
    require(len(keys) == 6, "panel")

    def one(k, method, coi, name):
        d = a.out / name
        if not a.audit:
            d.mkdir()
        m = roots / k / "pair.smv"
        sha = digest(m)
        require(
            prior[k]["status"] == "completed-safety-only"
            and total[k]["original"] == sha
            and total[k]["idle"]["status"] == "total",
            "proof",
        )
        require(
            not re.search(
                r"^\s*(?:FAIRNESS|JUSTICE|COMPASSION)\b", m.read_text(), re.M
            ),
            "fairness",
        )
        base = (a.base / "stage148" / k / "commands").read_text()
        cmd = 'check_ctlspec -p "AG !pr_placement"'
        require(
            base
            == (
                f"echo BEGIN139_load\nread_model -i {m.resolve()}\necho END139_load\n"
                "echo BEGIN139_go\ngo\necho END139_go\necho BEGIN139_primary\n"
                + cmd
                + "\necho END139_primary\nquit -x\n"
            ),
            "recipe",
        )
        script = ("set cone_of_influence\n" if coi else "") + (
            base
            if method == "ctl"
            else base.replace(cmd, 'check_invar -s backward -p "!pr_placement"')
        )
        f = d / "commands"
        log = d / "nusmv.log"
        args = ["NuSMV", "-dynamic", "-int"]
        if not a.audit:
            with f.open("x") as h:
                h.write(script)
            run = named.run_process(args, d, log, f, LIMIT)
            emit(
                d / "record.json",
                dict(**run, limit=LIMIT, args=args, command=digest(f), model=sha),
            )
        record = read(d / "record.json")
        require(
            record["model"] == sha
            and record["command"] == digest(f)
            and f.read_text() == script
            and record["limit"] == LIMIT
            and record["args"] == args
            and record["log"] == digest(log),
            "log",
        )
        state = assess(log.read_text(errors="replace"), record, method)
        return dict(
            **state,
            ref=prior[k]["answer"][2],
            reader_steps=plan[k]["jobs"][2:],
            model=sha,
            case=k,
            method=method,
            coi=coi,
            seconds=record["elapsed_ms"] / 1000,
            cpu_seconds=record["cpu_ms"] / 1000,
            max_rss_mib=record["rss_bytes"] / (1 << 20),
            log=record["log"],
        )

    records = {}
    with ThreadPoolExecutor(24) as pool:
        pending = {}
        for k, method, coi in itertools.product(
            keys, ("ctl", "backward"), (False, True)
        ):
            name = f"{k}-{method}-{int(coi)}"
            pending[pool.submit(one, k, method, coi, name)] = name
        for t in as_completed(pending):
            name = pending[t]
            records[name] = t.result()
            print(
                time.strftime("%X"),
                name,
                records[name]["status"],
                records[name]["last"],
                flush=True,
            )
    emit(a.out / "rows.json", records)
    print(Counter((x["method"], x["coi"], x["status"]) for x in records.values()))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for n in ("base", "out"):
        p.add_argument(n, type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
