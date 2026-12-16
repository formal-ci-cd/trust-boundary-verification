"""Compare per case, not only per group. Run compare_modes.py finish on both batches first."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v6"))
from long_order import check, read, sha


def compare(old, new):
    a, b = map(lambda p: read(p / "answers.json"), (old, new))
    result = {}
    check(len(a) == len(b) == 1466, "cases")
    for label, ids in [("grid", range(1250)), ("pairs", range(1250, 1466))]:
        delta = 0
        for i in ids:
            check(a[i]["status"] == b[i]["status"] == "match", "not accepted")
            answers = [v[i][m]["answers"] for v in (a, b) for m in ["bdd", "sat"]]
            check(len(answers[0]) == 9 and all(x == answers[0] for x in answers), "answer")
            for p in (old, new):
                check(sha(p / "bdd" / f"{i}.smv") == sha(p / "sat" / f"{i}.smv"), "models")
            delta += int(sha(old / "bdd" / f"{i}.smv") != sha(new / "bdd" / f"{i}.smv"))
        result[label] = {"same_answers": len(ids), "different_models": delta}
    result["logs"] = {m: sha(new / m / "traces.tgz") for m in ("bdd", "sat")}
    (new / "comparison.json").write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")
    print(result)


if __name__ == "__main__":
    compare(*map(Path, sys.argv[1:]))
