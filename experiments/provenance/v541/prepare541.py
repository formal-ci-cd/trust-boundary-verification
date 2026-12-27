"""Reproduce the existing rank and split without disclosing repository identities."""

import sys
from pathlib import Path

V = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(V / "v538"))
from archive538 import check, pairs, save
from structural538 import rank, select


def prepare(src):
    coords = []
    stat, selected = select(src / "cohort", limit=402, coordinates=coords)
    prior = pairs.read(src / "structure1/private.json")
    check(
        len(selected) == len(coords) == stat["deduplicated"] == 402
        and len(prior) == 100,
        "population",
    )
    rows = []
    for i, ((names, files), (project, revision)) in enumerate(
        zip(selected, coords, strict=True)
    ):
        contents = {n: h for n, (_, h) in files.items()}
        key = [contents[n] for n in names]
        if i < 100:
            check(
                prior[i]["inputs"] == key and prior[i]["support"] == contents,
                "first 100",
            )
        rows.append(
            {
                "project": project,
                "revision": revision,
                "names": names,
                "support": contents,
                "inputs": key,
            }
        )
    return rows


def stats(rows):
    check(
        len({r["project"] for r in rows})
        == len({tuple(r["inputs"]) for r in rows})
        == len(rows)
        == 402,
        "unique",
    )

    def texts(block):
        return {h for r in block for h in r["inputs"]}

    # Recreate the registration order, including after the sorted-key JSON round trip.
    fields = ("project", "revision", "names", "support", "inputs")
    check(all(set(row) == set(fields) for row in rows), "fields")
    ordered = [{k: row[k] for k in fields} for row in rows]
    early, late = rows[:100], rows[100:]
    result = {
        "overlap_texts": len(texts(early) & texts(late)),
        "ordered_digest": rank(ordered),
    }
    for name, block in [("development", early), ("evaluation", late)]:
        result[name] = {
            "pairs": len(block),
            "principal_texts": len(texts(block)),
            "support": sum(len(r["support"]) - 2 for r in block),
        }
    return result


if __name__ == "__main__":
    src, out = map(Path, sys.argv[1:])
    out.mkdir(mode=0o700)
    rows = prepare(src)
    save(out / "units.json", rows)
    result = stats(rows)
    save(out / "lock.json", result)
    print(result)
