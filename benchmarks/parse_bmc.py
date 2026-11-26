#!/usr/bin/env python3
"""NuSMV zigzag BMC の probe.log を 7 性質の判定表にする.

使い方: python3 benchmarks/parse_bmc.py <probe.log> [...]
形式: 「-- invariant !NAME   is true」= 到達不能証明（k-induction 閉局）
      「-- invariant !NAME   is false」= 反例発見（到達可能）
      未出現 = その bound 範囲では未決定
"""
import re
import sys
import json
from pathlib import Path

PROPS = ["transfer", "untrusted_saved", "untrusted_transfer",
         "privileged_untrusted_download", "untrusted_use",
         "privileged_untrusted_use", "possible_privileged_untrusted_use"]

TRUE_RE = re.compile(r"invariant\s+!(\w+)\s+is true")
FALSE_RE = re.compile(r"invariant\s+!(\w+)\s+is false")
BOUND_RE = re.compile(r"with bound (\d+)")


def parse(path: Path) -> dict:
    txt = path.read_text(errors="replace")
    verdicts = {}
    for m in TRUE_RE.finditer(txt):
        verdicts[m.group(1)] = "proven-unreachable"
    for m in FALSE_RE.finditer(txt):
        verdicts[m.group(1)] = "reachable"
    bounds = [int(m) for m in BOUND_RE.findall(txt)]
    out = {"file": str(path), "max_bound_reached": max(bounds) if bounds else None,
           "props": {p: verdicts.get(p, "undecided") for p in PROPS}}
    return out


def main():
    for arg in sys.argv[1:]:
        print(json.dumps(parse(Path(arg)), ensure_ascii=False))


if __name__ == "__main__":
    main()
