"""Can both searches share the same aggregate 210 seconds of solver deadlines?"""

import json
import shutil
import sys
from collections import Counter
from pathlib import Path

import alternative
from long_order import pack
from paired_bdd import commands
from paired_sat import CMD
from resolve import check, data, read, sha


def compare(root, mode, reverse=False):
    d = root / ("reverse" if reverse else "share")
    req = [commands()[1], CMD]
    if mode == "prepare":
        d.mkdir()
    files = [d / "order"]
    ids = []
    for j in range(88):
        b = root / "paired" / f"{2 * j + 1}.smv"
        s = root / "sat" / f"{j}.smv"
        check(
            sha(b) == sha(s)
            and (b.with_suffix(".in")).read_bytes() == req[0]
            and (root / "sat/commands").read_bytes() == req[1],
            "alignment",
        )
        start = (j + int(reverse)) % 2
        for k in (start, 1 - start):
            i = 2 * j + k
            ids.append(i)
            f = d / f"{i}.smv"
            q = d / f"{i}.in"
            if mode == "prepare":
                shutil.copyfile(s, f)
                q.write_bytes(req[k])
            check(sha(f) == sha(s) and q.read_bytes() == req[k], "drift")
            files.extend([f, q])
    seq = "".join(f"{i}\n" for i in ids)
    if mode == "prepare":
        files[0].write_text(seq)
        pack(d, files)
        return
    check(
        mode == "finish"
        and files[0].read_text() == seq
        and (d / "SHA256SUMS").read_text() == "".join(sha(f) + "  " + f.name + "\n" for f in files),
        "inputs",
    )
    stats = {}
    for n, raw, rec in data(d, ids):
        alternative.REQUEST = req[n % 2]
        verdict = alternative.verdict(raw, rec["exit"])
        check(verdict != "absent", "conflict")
        stats[n] = dict(**rec, status=verdict)

    def pattern(a, b):
        return "".join("1" if x else "0" for x in [a, b])

    old_b = read(root / "paired/answers.json")
    old_s = read(root / "sat/answers.json")
    counts = Counter()
    cross = Counter()
    for i in range(88):
        old = pattern(
            old_b[str(2 * i + 1)]["verdict"] == "present", old_s[i]["status"] == "present"
        )
        new = pattern(*[stats[2 * i + j]["status"] == "present" for j in (0, 1)])
        counts[new] += 1
        cross[old + " -> " + new] += 1
    report = {
        "order": ["backward-sift", "sat"],
        "seconds_each": 105,
        "inputs": sha(d / "SHA256SUMS"),
        "logs": sha(d / "traces.tgz"),
        "exits": Counter(v["exit"] for v in stats.values()),
        "patterns": counts,
        "comparison": cross,
    }
    (d / "answers.json").write_text(json.dumps(stats))
    (d / "summary.json").write_text(json.dumps(report, sort_keys=True, indent=2) + "\n")
    print(report)


if __name__ == "__main__":
    compare(Path(sys.argv[1]), sys.argv[2], sys.argv[3:] == ["reverse"])
