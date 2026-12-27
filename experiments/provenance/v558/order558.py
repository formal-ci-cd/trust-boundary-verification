"""Keep the aborted run separate. Require identical input, model and formulas when retrying."""

import sys
from pathlib import Path

from check558 import D, encode, ensure, projection, read_file, sha
from log539 import log_values


def compare(root):
    scope = "receive_00_0"
    case = read_file(D / "checks.json")["rows"][scope]
    raw = (root / "full558" / scope / "pair.smv").read_bytes()
    ensure(sha(raw) == case["model"], "model")
    extra, truth = projection("receive", False, False, 0)
    ensure(
        sha(extra) == case["ctl"]
        and encode(list(truth.values())) == encode(case["answers"]),
        "exact truth table",
    )
    del truth["FALSE"]  # The CLI adds its own initial-set check.
    defs = extra.split(b"CTLSPEC NAME")[0]
    spec = {f"test{i}": x for i, x in enumerate(truth)}
    part = "".join(f"CTLSPEC NAME {n} := {x};\n" for n, x in spec.items()).encode()
    model = (
        b"".join(
            x
            for x in raw.splitlines(keepends=True)
            if not x.startswith(b"CTLSPEC NAME ")
        )
        + defs
        + part
    )
    pair = root / "match-order"
    ensure(
        model == (pair / "check.smv").read_bytes()
        and spec == read_file(pair / "check.smv.map.json")["properties"],
        "changed conditions",
    )
    cases = {}
    for mode in ["standard", "dependency"]:
        log = (pair / (mode + ".log")).read_text()
        body = (pair / (mode + ".json")).read_text()
        event = read_file(pair / (mode + ".json"))
        ensure(
            ("job_order_mode: dependency" in log) == (mode == "dependency")
            and "timeout_seconds: 90\n" in log,
            "configuration",
        )
        if event["status"] == "timeout":
            ensure(
                mode == "dependency"
                and not event["properties"]
                and event["exit_code"] is None
                and event["seconds"] >= 90
                and log.split("--- verification summary ---")[1].strip()
                == body.strip(),
                "timeout",
            )
        else:
            ensure(encode(log_values(log, body)) == encode(truth), "answers")
        cases[mode] = {
            "status": event["status"],
            "seconds": event["seconds"],
            "answered": len(event["properties"]),
        }
    return {
        "probe": sha(model),
        "settings": scope,
        "limit_seconds": 90,
        "queries": list(truth),
        "runs": cases,
    }


if __name__ == "__main__":
    if len(sys.argv) == 2:
        sys.stdout.buffer.write(encode(compare(Path(sys.argv[1]))))
    else:
        d = read_file(D / "order.json")
        extra, expect = projection("receive", False, False, 0)
        ensure(
            d["settings"] == "receive_00_0"
            and d["queries"] == list(expect)[1:]
            and d["limit_seconds"] == 90,
            "shape",
        )
        a, b = [d["runs"][n] for n in ["standard", "dependency"]]
        ensure(
            a["status"] == "completed-with-unknown-coverage"
            and a["answered"] == 35
            and 0 < a["seconds"] < 90,
            "standard",
        )
        ensure(
            b["status"] == "timeout" and b["answered"] == 0 and b["seconds"] >= 90,
            "dependency",
        )
        print(
            "Identical 35 queries. Standard answered all, dependency timeout excluded."
        )
