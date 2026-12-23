"""Check paired hypotheses per input before aggregating."""

import sys
from collections import Counter
from pathlib import Path

from forks import MODES, V, need, read
from recount229 import export, store, unpack

P = Path(__file__).parent
BASE = V / "v229"


def score(rows):
    old = unpack(BASE)
    need(rows.keys() == old.keys(), "inventory")
    groups = {}
    for k, ([extra], runs) in rows.items():
        (family, noc), before = old[k]
        need(runs.keys() == MODES.keys() and extra >= 1, k)
        base = runs["no_cancel" if noc else "free"]
        need(all(base[t] == v for t, v in before["main"].items()), "baseline")
        for g in [family] + ([] if family == "control" else ["primary"]):
            group = groups.setdefault(
                g, {"modes": {}, "pairs": Counter(), "profiles": Counter()}
            )
            c = group["pairs"]
            c["n"] += 1
            for mode, a in runs.items():
                need(len(a) == 39, "columns")
                scores = group["modes"].setdefault(mode, Counter())
                scores.update(a)
                for t in ["p_neg", "p_tz", "p_rz", "ry_rz"]:
                    scores["spurious_" + t] += a["fork_" + t] and not a["fork_y_z"]
                    scores["lost_" + t] += a["fork_y_z"] and not a["fork_" + t]
                scores["different_states"] += (
                    a["via_y"] and a["via_z"] and not a["fork_y_z"]
                )
                scores["both_separate_d"] += a["d_y"] and a["d_z"] and not a["d_fork"]
                need(not a["d_fork"] or a["fork_y_z"], "subset checkpoint")
                need(
                    not a["fork_y_z"] or a["via_y"] and a["via_z"], "two possibilities"
                )
                need(not a["write"] or a["p"], "privilege")
                for name, less in runs.items():
                    if mode == name or any(
                        u > v for u, v in zip(MODES[name], MODES[mode], strict=True)
                    ):
                        continue
                    for t in a:
                        if t.startswith("no_extension") or t in (
                            "stuck",
                            "d_stuck",
                            "c_y_only",
                            "c_z_only",
                        ):
                            continue
                        c["monotonic_errors"] += a[t] and not less[t]
            for t in ["p", "write", "save", "fork_y_z", "d_fork"]:
                c["both_gain_" + t] += runs["both"][t] and not base[t]
                c["both_loss_" + t] += base[t] and not runs["both"][t]
            sig = "".join(str(int(runs[m]["fork_y_z"])) for m in MODES)
            group["profiles"][sig] += 1
    return groups


if __name__ == "__main__":
    if "--record" in sys.argv:
        export(P, read(Path(sys.argv[1]).read_bytes()))
        store(P / "summary.json", score(unpack(P)))
    res = score(unpack(P))
    need(res == read((P / "summary.json").read_bytes()), "live")
    for tag, c in res.items():
        print(tag, dict(c["profiles"]), c["pairs"]["monotonic_errors"])
    for m, s in res["primary"]["modes"].items():
        print(m, {t: v for t, v in s.items() if v})
