"""Matched interactive run on six long synthetic models, omitting the totality command only."""

from pathlib import Path
import re, sys, threading, resource, time, argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v126"))
from compare126 import inputs, check_solver, require, read, digest, emit
from trial121 import design99
from joint import named

LIMIT = 10800


def main(a):
    check_solver()
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    threading.stack_size(4 << 20)
    plan, models = inputs(a.base / "stage121", "four")
    control = a.base / "stage139"
    original = a.base / "stage121/four-check/rows.json"
    require(
        digest(original) == read(V / "v142/base.json")["four"]["records"], "original"
    )
    verdict = read(original)
    proof = a.base / "stage129/rows.json"
    require(digest(proof) == read(V / "v129/summary.json")["records"], "totality")
    total = read(proof)
    keys = [
        k
        for k, (_, x) in design99()
        if len(set(x["store"] + x["take"])) == 1 and x["index"] == 0
    ]
    require(len(keys) == 6, "panel")

    def run(k):
        d = a.out / k
        m = models / k / "pair.smv"
        require(
            verdict[k]["status"] == "completed-safety-only"
            and total[k]["original"] == digest(m)
            and total[k]["idle"]["status"] == "total",
            "model",
        )
        if not a.audit:
            d.mkdir()
        recipe = (control / (k + "-phase") / "commands").read_text()
        request = recipe.replace(
            "echo BEGIN139_total\ncheck_fsm\necho END139_total\n", ""
        )
        require(
            request
            == (
                f"echo BEGIN139_load\nread_model -i {m.resolve()}\necho END139_load\n"
                'echo BEGIN139_go\ngo\necho END139_go\necho BEGIN139_primary\ncheck_ctlspec -p "AG !pr_placement"\necho END139_primary\nquit -x\n'
            ),
            "only difference",
        )
        cmd = d / "commands"
        log = d / "result.log"
        args = ["NuSMV", "-dynamic", "-int"]
        if not a.audit:
            with cmd.open("x") as f:
                f.write(request)
            r = named.run_process(args, d, log, cmd, LIMIT)
            emit(
                d / "record.json",
                dict(cmd=args, script=digest(cmd), model=digest(m), limit=LIMIT, **r),
            )
        r = read(d / "record.json")
        require(
            r["cmd"] == args
            and digest(cmd) == r["script"]
            and cmd.read_text() == request
            and r["model"] == digest(m)
            and r["limit"] == LIMIT
            and r["log"] == digest(log),
            "record",
        )
        text = log.read_text(errors="replace")
        seq = re.findall(r"(?:BEGIN|END)139_\w+", text)
        expected = [
            l + n for n in ("load", "go", "primary") for l in ("BEGIN139_", "END139_")
        ]
        require(seq == expected[: len(seq)], "order")
        status = "timeout" if r["timeout"] else "unknown"
        ans = "unknown"
        if (
            not r["timeout"]
            and not r["exit"]
            and seq == expected
            and not re.search(
                r"type error|syntax error|unknown command|fatal|aborting|undefined",
                text,
                re.I,
            )
        ):
            body = text.split("BEGIN139_primary")[1].split("END139_primary")[0]
            hits = re.findall(
                r"^(?:NuSMV > )*-- specification AG !pr_placement[ \t]+is (true|false)[ \t]*$",
                body,
                re.M,
            )
            if len(hits) == 1 and text.count("-- specification ") == 1:
                status = "complete"
                ans = "reach" if hits == ["false"] else "unreachable"
        return dict(
            status=status,
            answer=ans,
            reference=verdict[k]["answer"][2],
            last=seq[-1] if seq else None,
            ms=r["elapsed_ms"],
            rss=r["rss_bytes"],
            model=r["model"],
            log=r["log"],
        )

    out = {}
    with ThreadPoolExecutor(6) as pool:
        tasks = {pool.submit(run, k): k for k in keys}
        for t in as_completed(tasks):
            k = tasks[t]
            out[k] = t.result()
            print(time.strftime("%X"), k, out[k]["status"], flush=True)
    emit(a.out / "rows.json", out)
    print(Counter(x["status"] for x in out.values()))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("base", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
