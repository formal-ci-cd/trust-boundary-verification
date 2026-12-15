"""Descriptive sensitivity to duplicate bytes and models. Does not assign risk labels."""

from collections import Counter, defaultdict
from pathlib import Path
import sys

from cohort_v3 import digest, load, lines, reconstruct
from consistency_audit import validate
from levels import save


def summarize(old, root, selection):
    validate(
        digest(selection) == "ab36cd700d31fd712bdd8ee0fc0f8b6069d313af731cde42ee0b6005e265cc9f",
        "changed selection",
    )
    data = load(selection)
    sample = data["sample"]
    validate(len({r["rank"] for r in sample}) == len(sample) == 500, "duplicate sample")
    index = lines(root / "accepted/rows.jsonl")
    validate([r["id"] for r in index] == list(range(500)), "changed IDs")
    named = {r["id"] for r in load(root / "receipt3/records.json") if r["n"]}
    objects = {r["id"] for r in load(root / "whole/records.json") if r["sites"]}
    validate(named <= objects and len(named) == 5 and len(objects) == 37, "observation population")
    groups = {x: defaultdict(list) for x in ("repository", "primary_bytes", "all_paths_and_bytes")}
    shapes = Counter()
    model = defaultdict(list)
    for i, files, name, _ in reconstruct(old, root):
        primary = digest(files[name])
        validate(primary == sample[i]["sha256"], "changed primary")
        complete = tuple(sorted((k, digest(p)) for k, p in files.items()))
        for group, key in zip(groups, (sample[i]["rank"], primary, complete), strict=True):
            groups[group][key].append(i)
        row = index[i]
        if row["status"] == "converted":
            model[row["sha"]].append(i)
            jobs = row["jobs"]
            bucket = "1" if jobs == 1 else "2-5" if jobs <= 5 else "6-20" if jobs <= 20 else "21+"
            validate(jobs > 0, "empty model")
            shapes[bucket] += 1
    counts = {}
    for group, items in groups.items():
        # The first ranked record is fixed regardless of the outcome.
        chosen = {ids[0] for ids in items.values()}
        counts[group] = dict(
            n=len(chosen),
            repeated_groups=sum(len(ids) > 1 for ids in items.values()),
            largest_group=max(map(len, items.values())),
            mixed_acceptance=sum(
                len({index[i]["status"] for i in ids}) > 1 for ids in items.values()
            ),
            accepted=sum(index[i]["status"] == "converted" for i in chosen),
            saves=sum(bool(index[i].get("objects")) for i in chosen),
            object_receipt=len(chosen & objects),
            named_receipt=len(chosen & named),
        )
    return dict(
        population=data["population"],
        source_sha256=digest(selection),
        groups=counts,
        compiled_jobs=dict(shapes),
        unique_emitted_models=len(model),
        models_with_saves=len({r["sha"] for r in index if r.get("objects")}),
        largest_model_group=max(map(len, model.values())),
    )


if __name__ == "__main__":
    result = summarize(*map(Path, sys.argv[1:4]))
    if len(sys.argv) > 4:
        save(Path(sys.argv[4]), result)
    else:
        validate(load(Path(__file__).with_name("denominators.json")) == result, "count drift")
    print(result)
