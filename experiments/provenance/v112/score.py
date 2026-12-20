"""Join independently checked initial-state, totality and four original safety obligations."""

from pathlib import Path
from collections import Counter
from statistics import median
from split import require, read, emit, digest, reduce_model
from phases import design99
import sys


def main(s, d):
    stages = s / "stage102"
    backward = s / "stage106/retry/bdd"
    idle = s / "stage111/grid"
    tables = {
        "models": stages / "models",
        "ctl": stages / "ctl",
        "coi": stages / "coi",
        "initial": backward,
        "idle": idle,
        "staged": d / "grid",
    }
    rows = {name: read(path / "rows.json") for name, path in tables.items()}
    require(all(v.keys() == rows["models"].keys() for v in rows.values()), "cohort")
    pins = {name: digest(path / "rows.json") for name, path in tables.items()}
    require(
        pins["models"]
        == "57b39d94f7faa55c904fe0662c6fa82b3d27adfad0b9907bd3c423e7af029a84",
        "pin",
    )
    totals = Counter()
    times = []
    for k, (f, x) in design99():
        m = tables["models"] / k / "pair.smv"
        b = read(backward / k / "record.json")
        raw = backward / k / "answer.json"
        require(
            b["smv"] == digest(m) == rows["models"][k]["model"]
            and b["log"] == digest(raw)
            and b["verify"] == digest(backward / k / "verify.log"),
            "initial archive",
        )
        info = read(raw)
        require(
            info["initial_states_nonempty"] is True and info["exit_code"] == 0,
            "initial",
        )
        proof = rows["idle"][k]
        code, n = reduce_model(m.read_text())
        for tag, field, src, verdict in [
            ("-idle", "idle", code, "total"),
            ("-blocked", "negative", code + "TRANS pc_j0 != done\n", "blocked"),
        ]:
            base = idle / (k + tag)
            require(
                (base / "idle.smv").read_text() == src
                and digest(base / "nusmv.log") == proof[field]["log"]
                and proof[field]["status"] == verdict,
                "totality",
            )
        st = rows["staged"][k]
        require(
            st["log"] == digest(tables["staged"] / k / "nusmv.log")
            and read(tables["staged"] / k / "raw.json")["smv"] == b["smv"],
            "formula archive",
        )
        expected = rows["coi"][k]["expected"]
        require(
            rows["coi"][k]["result"] == expected
            and expected[2] == x["expected"]["scoped"] == rows["initial"][k]["answer"],
            "previous",
        )
        ctl = rows["ctl"][k]
        if ctl["match"]:
            require(ctl["result"] == expected, "ctl")
        if "unknown" not in st["answers"]:
            require(st["answers"] == expected, "four answers")
            times.append(st["ms"] / 1000)
            totals["jointly_checked"] += 1
            totals["also_ctl"] += ctl["match"]
            totals["after_ctl_timeout"] += not ctl["match"]
            totals["placed"] += expected[2] == "reach"
        else:
            totals["unknown"] += 1
        totals["n"] += 1
    emit(
        d / "summary.json",
        dict(
            pins=pins,
            counts=totals,
            median_4_checks_s=round(median(times), 3),
            max_4_checks_s=round(max(times), 3),
        ),
    )
    print(totals)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
