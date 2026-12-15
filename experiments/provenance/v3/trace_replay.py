"""Check the actual pre-state of the first receipt in a printed counterexample.
No workflow code, filenames or privileges are used. Not a full transition checker.
"""

import re
from pathlib import Path
import sys

from consistency_audit import validate, logs
from cohort_v3 import load
from levels import save
from receipt_audit import check


def steps(data, depth=None):
    raw = data.decode().replace("NuSMV > ", "")
    segments = re.split(r"^(?:LIVE|COMPLETE) *$", raw, flags=re.M)
    validate(len(segments) == 3, "missing answer bounds")
    probe = segments[1]
    if depth is None:
        validate(
            re.findall(r"^-- invariant (.*?) +is (true|false) *$", probe, re.M)
            == [("!v3_received", "false")],
            "wrong query",
        )
    else:
        validate(
            re.findall(r"^-- specification +(.*?) +is (true|false) *$", probe, re.M)
            == [("G !v3_received", "false")],
            "wrong bounded query",
        )
    pieces = re.split(r"^ *-> State: (\d+\.\d+) <- *$", probe, flags=re.M)
    validate(len(pieces) >= 5, "missing pre-state")
    if depth is not None:
        validate(len(pieces) == 2 * (depth + 1) + 1, "wrong trace depth")
    number = 2 if depth is None else 1
    state = {}
    for i in range(1, len(pieces), 2):
        validate(pieces[i] == f"{number}.{i // 2 + 1}", "incomplete sequence")
        delta = re.findall(r"^ +([a-zA-Z0-9_]+) = (\S+) *$", pieces[i + 1], re.M)
        validate(len(dict(delta)) == len(delta), "ambiguous update")
        state.update(delta)
        yield state.copy()


def inspect(model, log, depth=None):
    refs = re.findall(r"\(((?:object|member)_receipt_\d+) & !(v3_seen_\w+)\)", model)
    causes = re.findall(
        r"^  next\((v3_seen_\w+)\) := \1 \| \((object_\d+) & (?:(object_\d+_member_\w+_present) & )?(outcome_j\d+_s\d+) = v73756363657373\);$",
        model,
        re.M,
    )
    origins = {k: (o, m, s) for k, o, m, s in causes}
    validate(
        len(dict(refs)) == len(refs) > 0
        and len(origins) == len(causes)
        and set(origins) == {k for _, k in refs},
        "ambiguous binding",
    )
    states = list(steps(log, depth))
    if depth is not None:
        cut = next((i for i, v in enumerate(states) if v["v3_received"] == "TRUE"), 0)
        validate(
            cut > 0 and all(v["v3_received"] == "TRUE" for v in states[cut:]),
            "missing or nonpersistent receipt",
        )
        states = states[: cut + 1]
    for state in states[:-1]:
        validate(
            state["v3_received"] == "FALSE" and all(state[r] == "FALSE" for r, _ in refs),
            "earlier receipt",
        )
    prev, now = states[-2:]
    received = [(r, k) for r, k in refs if now[r] == "TRUE"]
    validate(received and now["v3_received"] == "TRUE", "missing transfer")
    for r, k in received:
        o, m, s = origins[k]
        validate(
            now[k] == "TRUE" and prev[o] == "TRUE" and prev[s] == "v73756363657373",
            "missing previous origin",
        )
        if m:
            validate(m.startswith(o + "_member_") and prev[m] == "TRUE", "missing member")
        else:
            validate(
                prev[o + "_untrusted"] == now[r + "_untrusted"]
                and prev[r + "_untrusted"] == "FALSE",
                "receipt origin changed",
            )
    return len(states) - 1, len(received)


def check_all(root, kind):
    totals, rows = check(root, kind)
    named = kind == "named"
    data = logs(root / ("receipt-traces.tgz" if named else "whole-traces.tgz"), rows)
    folder = root / ("receipt3" if named else "whole")
    results = [
        inspect((folder / f"{r['id']}.smv").read_text(), data[f"{r['id']}/solver.log"])
        for r in rows
        if r["existence"] == "present"
    ]
    return dict(
        inputs=totals["count"],
        positive_traces=len(results),
        simultaneous_receipts=sum(n for _, n in results),
        min_transitions=min(d for d, _ in results),
        max_transitions=max(d for d, _ in results),
    )


if __name__ == "__main__":
    summary = {k: check_all(Path(sys.argv[1]), k) for k in ("named", "whole")}
    if len(sys.argv) > 2:
        save(Path(sys.argv[2]), summary)
    else:
        validate(summary == load(Path(__file__).with_name("trace-results.json")), "replay drift")
    print(summary)
