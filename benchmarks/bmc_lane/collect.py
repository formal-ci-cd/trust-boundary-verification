#!/usr/bin/env python3
"""probe.log 一本から判定+反例 k+警告を抽出して JSON 行を出す.

k 定義: NuSMV BMC 反例トレースの state 数 - 1 (6 states = k=5、mutation-bmc-v4.md の
k=5 記録と揃う)。使い方: python3 collect.py <probe.log> [...]
"""
import re, json, sys
from pathlib import Path

PROPS = ["transfer", "untrusted_saved", "untrusted_transfer",
         "privileged_untrusted_download", "untrusted_use",
         "privileged_untrusted_use", "possible_privileged_untrusted_use"]
FALSE_RE = re.compile(r"invariant\s+!(\w+)\s+is false")
TRUE_RE = re.compile(r"invariant\s+!(\w+)\s+is true")
BOUND_RE = re.compile(r"with bound (\d+)")
WARN_RE = re.compile(r"^Warning: cannot assign value \d+ to variable (\S+)")


def collect(path: Path) -> dict:
    txt = path.read_text(errors="replace")
    lines = txt.splitlines()
    verdicts, ks = {}, {}
    for i, l in enumerate(lines):
        m = FALSE_RE.search(l)
        if m:
            p = m.group(1)
            states = 0
            for j in range(i + 1, len(lines)):
                s = lines[j]
                if s.startswith("-- as demonstrated"):
                    continue
                if s.startswith("-- "):
                    break
                if s.startswith("  -> State:"):
                    states += 1
            verdicts[p] = "reachable"
            ks[p] = max(states - 1, 0) if states else None
        m = TRUE_RE.search(l)
        if m and m.group(1) not in verdicts:
            verdicts[m.group(1)] = "proven-unreachable"
    bounds = [int(x) for x in BOUND_RE.findall(txt)]
    warns = [x for x in lines if x.startswith("Warning:")]
    warn_vars = sorted(set(WARN_RE.match(x).group(1)
                           for x in warns if WARN_RE.match(x)))
    rc = None
    m = re.search(r"^EXIT (\d+)", txt, re.M)
    if m:
        rc = int(m.group(1))
    exit_note = None
    if rc == 124 or rc == 137:
        exit_note = "timeout-killed"
    return {"file": str(path), "exit": rc, "exit_note": exit_note,
            "max_bound_reached": max(bounds) if bounds else None,
            "props": {p: {"verdict": verdicts.get(p, "undecided"),
                          "k": ks.get(p)} for p in PROPS},
            "warning_lines": len(warns), "warning_vars": warn_vars}


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        print(json.dumps(collect(Path(arg)), ensure_ascii=False))
