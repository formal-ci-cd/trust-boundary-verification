"""Retry identical timed-out CTL programs and separate termination from nesting."""

import re
import resource
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v220"))
from byquestion import (
    larger,
    parse_results,
    probe,
    read,
    record,
    require,
    selected,
    sha,
    trial,
)

EXTRA = {
    "end": "aux_end",
    "yes": "aux_yes",
    "no": "aux_no",
    "from_c": "(aux_ready & EF pr_object_restored)",
    "finish": "(aux_ready & EF aux_end)",
}
LIMIT = 21600


def registry(src):
    meta = read(src / "metadata.json")
    require(
        meta == read(V / "v213/metadata.json")
        and sha(Path(shutil.which("NuSMV")).read_bytes()) == meta["solver"],
        "solver",
    )
    all_rows = read(src / "rows.json")
    require(all_rows == read(V / "v213/rows.json"), "original ledger")
    individual = read(V / "v220/results.json")
    singles = read(V / "v219/results.json")
    out = {}
    for k, r in larger().items():
        width, same = r["args"]
        if width < 24:
            continue
        old = all_rows[k]
        _, labels = selected(src / k, old)
        expected = r["expected"]
        raw = (src / k / "queries.smv").read_text()

        def register(row, mode, tag, body, expressions, goals, k=k, raw=raw):
            name = k + "-" + tag
            require(
                name not in out
                and raw.partition("CTLSPEC FALSE;")[0]
                == body.partition("CTLSPEC FALSE;")[0],
                "unique query",
            )
            if row:
                require(
                    row["status"] == "timeout"
                    and row["answers"] is None
                    and row.get("single", sha(raw.encode())) == sha(body.encode()),
                    "not a timeout or not original",
                )
            out[name] = {
                "text": body,
                "tags": expressions,
                "answers": goals,
                "mode": mode,
                "source": sha(raw.encode()),
                "retry": row is not None,
            }

        for mode in ("all", "coi"):
            register(old[mode], mode, mode, raw, labels, expected)
        if width != 31:
            continue
        for i in (2, 5, 6, 7, 8):
            text, expr = probe(raw, i)
            if i == 2:
                prev = {**singles[k]["all"], "single": singles[k]["single"]}
                mode = "all"
            else:
                prev = individual[k + "-" + str(i)]
                mode = "coi"
            register(prev, mode, "q" + str(i), text, expr, [expected[i - 1]])
        for q, body in EXTRA.items():
            expr = "AG !" + body
            text = (
                raw.partition("CTLSPEC FALSE;")[0]
                + "CTLSPEC FALSE;\nCTLSPEC "
                + expr
                + ";\n"
            )
            register(
                None,
                "coi",
                q,
                text,
                ["FALSE", expr],
                [same if q in ("yes", "from_c") else True],
            )
    require(
        len(out) == 32 and sum(item["retry"] for item in out.values()) == 22,
        "membership",
    )
    return out


def run(d, row, audit, end, limit=LIMIT, forward=False):
    if not audit:
        d.mkdir()
        (d / "probe.smv").write_text(row["text"])
    require((d / "probe.smv").read_bytes() == row["text"].encode(), "probe")
    flags = ["-coi"] if row["mode"] == "coi" else []
    cmd = [
        "NuSMV",
        "-dynamic",
        *([] if forward else ["-df"]),
        "-dcx",
        *flags,
        "probe.smv",
    ]
    rec = trial(d, cmd, "run", limit, audit, end)
    body = (d / "run.log").read_text(errors="replace")
    result = parse_results(rec, body, row["tags"])
    if "Out of memory allocating" in body:
        result.update(status="oom", answers=None)
    if result["status"] == "ok":
        require(
            len(re.findall(r"(?m)^-- specification ", body)) == len(row["tags"]),
            "extra",
        )
    result.update(
        original=row["source"],
        probe=sha(row["text"].encode()),
        exit=rec["exit"],
        expected=row["answers"],
        mode=row["mode"],
        retry=row["retry"],
    )
    if forward:
        result["forward"] = True
    record(d / "result.json", result, audit)
    return result


def main(src, d, end, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    plan = registry(src)
    if not audit:
        require(time.time() + LIMIT + 60 < end, "time")
        d.mkdir()
    record(
        d / "plan.json",
        {k: {**r, "text": sha(r["text"].encode())} for k, r in plan.items()},
        audit,
    )
    rows = {}
    with ThreadPoolExecutor(32) as pool:
        jobs = {pool.submit(run, d / k, v, audit, end): k for k, v in plan.items()}
        for f in as_completed(jobs):
            name = jobs[f]
            item = f.result()
            rows[name] = item
            if not audit:
                print(name, item["status"], item["answers"], item["ms"], flush=True)
    record(d / "results.json", rows, audit)
    print(
        len(rows),
        "matched",
        sum(x["answers"] == x["expected"] for x in rows.values()),
        "disagreement",
        [
            k
            for k, x in rows.items()
            if x["answers"] is not None and x["answers"] != x["expected"]
        ],
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]), "--audit" in sys.argv)
