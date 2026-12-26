"""Count settings, generations and matched contrasts directly from the observed bit vectors."""

import gzip
from collections import Counter

from trial444 import PINS, REGISTRATION, D, design, trial


def score():
    trial.require(trial.pin(design) == REGISTRATION, "registration")
    data = {}
    models = set()
    answers = Counter()
    shapes = set()
    for stage in ("pilot", "rest"):
        doc = trial.read(gzip.decompress((D / f"{stage}.json.gz").read_bytes()))
        totals = trial.check(doc, stage, design=design, pins=PINS)
        trial.require(
            totals["answers"] == totals["planned"] == totals["agreement"]
            and totals["extra_diagnostic"] == 0,
            stage,
        )
        for k, (y, labels) in trial.panel(stage, design).items():
            r = doc["rows"][k]
            trial.require(k not in data and len(labels) == 43, k)
            models.add(r["model"])
            shapes.add((y["source.yml"], y["reader.yml"]))
            data[k] = dict(
                zip(sorted(labels), (b == "1" for b in r["bits"]), strict=True)
            )
    trial.require(len(data) == 768, "settings")
    pairs = Counter()
    by_mode = Counter()
    cells = Counter()
    for args in design.settings():
        order, modes, split, delete, fixed, reader, token = args
        current = data[design.key(*args)]
        answers[split, "boundary"] += current["no_pr_artifact_boundary"]
        for i in (0, 1):
            stem = f"no_delivery_object_{i}_"
            chain = [
                current[stem + "saved_entry_gain"]
                and current[stem + "saved_entry_plain"],
                current[stem + "saved_same_initial"],
                current[stem + "saved_entry_both_received"],
                current[stem + "sent_entry_both_received"],
            ]
            trial.require(chain == sorted(chain, reverse=True), args)
            for n, v in zip(("any", "initial", "saved", "sent"), chain, strict=True):
                answers[split, n] += v
        if split == "0":
            continue
        atomic = data[design.key(order, modes, "0", delete, fixed, reader, token)]
        pairs["total"] += 1
        if atomic != current:
            pairs["changed"] += 1
            by_mode[order, modes, delete, fixed] += 1
        for n, v in current.items():
            if atomic[n] != v:
                pairs["added" if v else "lost"] += 1
                cells[
                    n.replace("object_1", "object_i").replace("object_0", "object_i")
                ] += 1
    print(len(shapes), "YAML pairs", len(models), "models", len(data), "settings")
    print(answers, pairs, by_mode, cells, sep="\n")
    return answers, pairs, by_mode, cells


if __name__ == "__main__":
    score()
