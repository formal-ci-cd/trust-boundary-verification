"""Post hoc SAT cross-check on the exact 88 BDD inputs."""

import json
import shutil
import sys
from collections import Counter
from pathlib import Path

import alternative
from resolve import check, data, read, sha

# isort: split
from long_order import pack
from records import distribution

CMD = b"""set cone_of_influence
read_model -i model.smv
go_bmc
echo START
check_invar_bmc_inc -a zigzag -k 1 -p "FALSE"
echo CORE
check_invar_bmc_inc -a zigzag -k 32 -p "!v3_received"
echo END
quit
"""


def main(root, mode):
    alternative.REQUEST = CMD
    if mode == "control":
        alternative.control(root / "test-sat")
        return
    src = root / "paired"
    d = root / "sat"
    ids = list(range(88))
    if mode == "prepare":
        d.mkdir()
    order = "".join(str(i) + "\n" for i in ids)
    if mode == "prepare":
        (d / "commands").write_bytes(CMD)
        (d / "order").write_text(order)
    check((d / "commands").read_bytes() == CMD and (d / "order").read_text() == order, "query")
    files = [d / "commands", d / "order"]
    for i in ids:
        target = d / f"{i}.smv"
        old = src / f"{i * 2}.smv"
        if mode == "prepare":
            shutil.copyfile(old, target)
        check(sha(old) == sha(src / f"{i * 2 + 1}.smv") == sha(target), "changed input")
        files.append(target)
    if mode == "prepare":
        pack(d, files)
        return
    check(
        mode == "finish"
        and (d / "SHA256SUMS").read_text() == "".join(sha(f) + "  " + f.name + "\n" for f in files),
        "manifest",
    )
    baseline = read(src / "answers.json")
    check(len(baseline) == 176, "cohort")
    patterns = Counter()
    reasons = Counter()
    records = []
    for i, log, m in data(d, ids):
        v = alternative.verdict(log, m["exit"])
        check(v != "absent", "contradiction")
        statuses = [baseline[str(2 * i + j)]["verdict"] for j in range(2)] + [v]
        patterns["".join("1" if k == "present" else "0" for k in statuses)] += 1
        reason = (
            "answer"
            if v == "present"
            else "timeout"
            if m["exit"] == 124
            else "memory"
            if b"memory" in log.lower()
            else "bound"
            if b"no proof or counterexample found with bound 32" in log and not m["exit"]
            else "other"
        )
        reasons[reason] += 1
        records.append(dict(**m, status=v, reason=reason))
    report = {
        "order": ["default", "backward-sift", "sat"],
        "patterns": patterns,
        "reasons": reasons,
        "exit": Counter(r["exit"] for r in records),
        "answered_ms": distribution([r["elapsed_ms"] for r in records if r["status"] == "present"]),
        "pin": sha(d / "SHA256SUMS"),
        "logs": sha(d / "traces.tgz"),
    }
    (d / "answers.json").write_text(json.dumps(records, indent=2))
    (d / "summary.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(report)


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2])
