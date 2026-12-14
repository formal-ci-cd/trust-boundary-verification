"""Create the comparison tables from archived results, without editing any evidence."""
from collections import Counter
import csv
import json
from pathlib import Path
import sys

from current import FLAGS, HERE, ROOT, read, sha


def write(out, name, rows):
    with (out / name).open("x") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def main(base, out):
    out.mkdir()
    index = base / "reproduced/evidence-index.json"
    if sha(index) != "d0666509514ef164d533f98ecc2fa1aa4f6486490e0e73fd44b018806bd16605":
        raise ValueError("October results have changed")
    prior = read(index)
    matrix, first_inputs, first_models, probes = [], {}, {}, []
    for d in sorted((base / "rust").iterdir()):
        a = read(d / "result.json")
        if not a["answers"] or a["rc"] or set(a["queries"]) != set(a["answers"]):
            raise ValueError(d)
        for path, key in [("nusmv.log", "log_sha"), ("model.smv", "model"), ("query.txt", "request_sha")]:
            if sha(d / path) != a[key]:
                raise ValueError(d / path)
        if d.name.startswith("A"):
            probes.extend(dict(case=d.name, predicate=k, reachable=v, model=a["model"])
                          for k, v in a["answers"].items())
            continue
        ident = tuple(a["files"].items())
        matrix.append(dict(id=d.name, group=a["group"], variant=a["variant"], october=a["october"],
                           same_pair_as=first_inputs.setdefault(ident, d.name),
                           same_model_as=first_models.setdefault(a["model"], d.name),
                           coverage=a["coverage"], objects=a["objects"], **a["answers"],
                           changed_vs_rust_53f3550="|".join(k for k in FLAGS if a["answers"][k] != a["previous"][k]),
                           model=a["model"]))
    if len(matrix) != 68 or len({p["case"] for p in probes}) != 16:
        raise ValueError("incomplete replay")
    print(len(first_inputs), "pairs,", len(first_models), "models,", len(probes), "local predicates")
    print(Counter(r["october"] for r in matrix))
    write(out, "matrix.csv", matrix)
    write(out, "artifact.csv", probes)
    rows = read(base / "tan/models.json")
    write(out, "tanstack.csv", [dict(case=k, objects=a["objects"], model=a["model"],
        **{q: (a["answers"] or {}).get(q, "NA") for q in rows["pre-incident-bound"]["queries"]})
        for k, a in rows.items()])
    xeon = HERE.parents[1] / "public-cases/registry/evaluation/xeon-results.csv"
    previous = []
    with xeon.open() as f:
        reference = list(csv.DictReader(f))
    for r in reference:
        d = base / "cross" / r["id"]
        a = read(d / "result.json")
        art, cache = a["artifact"], a["cache"]
        if len(a["inputs"]) != int(r["yaml"]):
            raise ValueError(d)
        for k in ["artifact", "cache"]:
            if not a[k]["rc"] and sha(d / k / "analysis.json") != a[k]["report"]:
                raise ValueError(d / k)
        previous.append(dict(id=r["id"], yaml=r["yaml"], artifact_rc=art["rc"],
            artifact_paths=art.get("paths", "NA"), cache_rc=cache["rc"],
            cache_pairs=cache.get("candidates", "NA"), cache_paths=cache.get("paths", "NA"),
            artifact_decision="|".join(art.get("statuses", {})) or "NA",
            cache_decision="|".join(cache.get("statuses", {})) or "NA",
            rust_model=r["model_sha256"], rust_full=r["verification"], coverage=r["coverage"]))
    write(out, "cross.csv", previous)
    for k in ("artifact", "tanstack"):
        file = base / "old" / prior["baselines"][k]["savedComparison"]
        print(k, "archived comparison", sha(file))


if __name__ == "__main__":
    main(*(Path(s).resolve() for s in sys.argv[1:]))
