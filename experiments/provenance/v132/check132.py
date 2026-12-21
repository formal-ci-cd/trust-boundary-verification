"""Check individual effects on the error subset and invariance of the comparison set."""

from pathlib import Path
from collections import Counter
import sys

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v130"))
from check130 import read, need, sha, json


def main(base):
    result = {}
    for n in ("122", "124", "128"):
        old = base / "stage130/repeat" / n
        new = base / "stage132/repeat" / n
        records = read(V / "v130/summary.json")[n]
        need(
            sha(old / "grid/rows.json") == records["records"]
            and sha(new / "plan.json") == sha(old / "plan.json"),
            n,
        )
        a, b = [read(h / "grid/rows.json") for h in (old, new)]
        need(set(a) == set(b) == set(read(old / "plan.json")), n)
        truth = read(V / ("v" + n) / "selection.json")
        count = Counter()
        traces = {}
        for k, r in b.items():
            cell, mode = k.split("-")
            err = truth[cell][mode].get("error") == "ENOTDIR"
            count["conditions"] += 1
            count["reference_error"] += err
            need(("selector-parent-file" in r["general"]["codes"]) == err, k)
            for dialect in ("general", "pair"):
                pre = a[k][dialect]
                post = r[dialect]
                if "rejected" in post or "rejected" in pre:
                    need(dialect == "pair" and pre == post, k)
                    count["pair_rejected"] += 1
                    continue
                need(pre["paths"] == post["paths"], k)
                old_ans, new_ans = [v["results"]["sat"]["answer"] for v in (pre, post)]
                need(
                    new_ans == post["results"]["backward"]["answer"]
                    and new_ans["initial"] == "reach",
                    k,
                )
                count["models"] += 1
                if err:
                    count["error_models"] += 1
                    need(set(new_ans.values()) <= {"reach", "unreachable"}, k)
                    need(
                        all(
                            t == "unreachable"
                            for q, t in new_ans.items()
                            if q != "initial"
                        ),
                        k,
                    )
                    if old_ans != new_ans:
                        count["changed_" + dialect] += 1
                        traces.setdefault(k, {})[dialect] = {
                            "before": old_ans,
                            "after": new_ans,
                        }
                else:
                    need(
                        pre["model"] == post["model"]
                        and pre["mapping"] == post["mapping"]
                        and old_ans == new_ans,
                        k,
                    )
                    count["identical_models"] += 1
        result[n] = dict(rows=sha(new / "grid/rows.json"), counts=count, changes=traces)
        print(n, count)
    file = base / "stage132/summary.json"
    out = (json.dumps(result, sort_keys=True, indent=2) + "\n").encode()
    if not file.exists():
        with file.open("xb") as h:
            h.write(out)
    need(file.read_bytes() == out, "saved result")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
