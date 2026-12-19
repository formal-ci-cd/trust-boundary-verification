"""Direct state enumeration and NuSMV on three ticks and an independent variable."""

import argparse
import re
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v49"))
from run import read, write, require, sha, named


def reference(step, initial, gate, inv):
    states = {
        (0, z)
        for z in (0, 1)
        if (True, z, not z, False)[initial] and (not inv or not z)
    }
    if not states:
        return "empty", False
    todo = list(states)
    dead = False
    while todo:
        i, z = todo.pop()
        progresses = False
        for take in (False, True):
            if not (True, not z, z, False, take, not take, z == take, i == 0)[gate]:
                continue
            changed = (True, False, take, not z)[step]
            j = int(not z)
            if inv and j:
                continue
            nxt = (min(i + int(changed), 2), j)
            progresses = True
            if nxt not in states:
                states.add(nxt)
                todo.append(nxt)
        dead |= not progresses
    return ("reach" if any(i == 2 for i, z in states) else "unreachable"), dead


def spec(step, initial, gate, inv):
    start = ["TRUE", "z", "!z", "(z & !z)"][initial]
    trans = ["TRUE", "!z", "z", "(z & !z)", "take", "!take", "z = take", "tick = 0"][
        gate
    ]
    move = ["TRUE", "FALSE", "take", "!z"][step]
    constraint = "!z" if inv else "TRUE"
    return f"""MODULE main
VAR
  tick : 0..2;
  z : boolean;
IVAR
  take : boolean;
ASSIGN
  init(tick) := 0;
  next(tick) := case tick = 0 & ({move}) : 1; tick = 1 & ({move}) : 2; TRUE : tick; esac;
  next(z) := !z;
INIT {start}
TRANS {trans}
INVAR {constraint}
DEFINE bad := tick = 2;
CTLSPEC NAME task := AG !bad;
DEFINE
  tbv_initial_probe := TRUE;
  tbv_primary_target := bad;
"""


BASE = """read_model -i input.smv
go
dynamic_var_ordering -e sift
echo TBV_WINDOW_INITIAL
check_invar -s backward -p "!tbv_initial_probe"
echo TBV_WINDOW_TARGET
check_invar -s backward -p "!tbv_primary_target"
echo TBV_WINDOW_DONE
quit -x
"""


def trial(a, par):
    key = "".join(map(str, par))
    want, dead = reference(*par)
    row = dict(expected=want, dead=dead)
    for mode in ("original", "coi"):
        d = a.out / key / mode
        stream = ("set cone_of_influence\n" if mode == "coi" else "") + BASE
        if not a.audit:
            d.mkdir(parents=True)
            (d / "input.smv").write_text(spec(*par))
            (d / "commands").write_text(stream)
            raw = named.run_process(["NuSMV", "-int"], d, d / "log", d / "commands", 30)
            write(d / "process.json", raw)
        r = read(d / "process.json")
        text = (d / "log").read_text(errors="replace")
        require(
            (d / "commands").read_text() == stream
            and (d / "input.smv").read_text() == spec(*par)
            and sha(d / "log") == r["log"],
            "input",
        )
        result = "unknown"
        if (
            not r["exit"]
            and not r["timeout"]
            and not re.search(r"\b(error|fatal|undefined|aborting)\b", text, re.I)
        ):
            windows = re.split(r"TBV_WINDOW_(?:INITIAL|TARGET|DONE)", text)
            if len(windows) == 4:
                first = re.findall(
                    r"-- invariant\s+!tbv_initial_probe\s+is (true|false)", windows[1]
                )
                second = re.findall(
                    r"-- invariant\s+!tbv_primary_target\s+is (true|false)", windows[2]
                )
                if first == ["true"]:
                    result = "empty"
                if first == ["false"] and len(second) == 1:
                    result = "reach" if second[0] == "false" else "unreachable"
        row[mode] = result
    return key, row


def main(a):
    if not a.audit:
        a.out.mkdir()
    with ThreadPoolExecutor(6) as pool:
        rows = dict(
            pool.map(
                lambda p: trial(a, p), product(range(4), range(4), range(8), range(2))
            )
        )
    counts = Counter()
    for r in rows.values():
        c = "empty" if r["expected"] == "empty" else "dead" if r["dead"] else "total"
        counts["/".join([c, r["expected"], r["original"], r["coi"]])] += 1
    report = dict(counts=counts, rows=rows, solver=sha(Path(shutil.which("NuSMV"))))
    p = a.out / "summary.json"
    if not a.audit:
        write(p, report)
    require(read(p) == report, "audit")
    print(counts)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("out", type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
