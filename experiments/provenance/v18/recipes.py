"""Independently match commands to each query window in the long run."""

import argparse
import re
from collections import Counter
from pathlib import Path

from cohort import digest, read, require, write

# Full membership is checked separately for the first batches and final cells.
BATCHES = {
    "sat32": (184, 32),
    "bdd1": (5, 0),
    "bdd2": (67, 0),
    "bdd3": (3, 0),
    "explicit-last": (1, 0),
    "named": (177, 64),
    "bdd-named": (19, 0),
    "order": (6, 8),
    "absent": (5, 8),
    "strong-live": (37, 6),
    "strong-receipt": (9, 6),
    "strong-previous": (13, 6),
    "strong-blocked": (2, 6),
    "strong-explicit": (2, 3),
}


def parse(text, keys, bound, fast):
    lines = text.splitlines()
    start = (
        ["read_model -i q.smv", "go_bmc"]
        if bound
        else [
            "set cone_of_influence",
            "read_model -i q.smv",
            "go",
            "dynamic_var_ordering -e sift",
        ]
    )
    require(
        lines[: len(start)] == start and lines[-1] == ("quit -x" if fast else "quit"),
        "solver setup",
    )
    body = lines[len(start) : -1]
    require(
        len(body) == 3 * len(keys) and body[0] == "echo BEGIN_initial_V16", "windows"
    )
    names = []
    for begin, op, end in zip(body[0::3], body[1::3], body[2::3], strict=True):
        m = re.fullmatch(r"echo BEGIN_(\w+)_V16", begin)
        require(m is not None, "bad beginning")
        name = m[1]
        require(end == "echo END_" + name + "_V16", "bad ending")
        expected = (
            f"check_invar_bmc_inc -a zigzag -k {bound}"
            if bound
            else "check_invar -s backward"
        )
        require(op == expected + f' -p "!v16_{name}"', "wrong property")
        names.append(name)
    require(set(names) == set(keys) and len(set(names)) == len(names), "membership")
    return names


def verify(root, batch, logfile):
    folder = root / batch
    expected, bound = BATCHES[batch]
    strong = batch.startswith("strong-") or batch in ["order", "absent"]
    named = batch in ["named", "bdd-named"]
    fast = batch in ["strong-explicit", "explicit-last"]
    meta = "check.json" if strong else "row.json" if named else "final.json"
    files = sorted(folder.rglob("commands"))
    require(
        len(files) == expected
        and {p.parent for p in files} == {p.parent for p in folder.rglob(meta)},
        batch + " jobs",
    )
    if not strong:
        settings = read(folder / "settings.json")
        require(
            settings["solver"] == read(root / "sat32/settings.json")["solver"],
            "different solver",
        )
        method = settings.get("method", settings.get("mode"))
        require(
            (method == "backward" and not bound)
            or (method == "sat" and bound == settings["bound"]),
            "wrong method",
        )
        if "queue" in settings:
            require(
                sorted(settings["queue"])
                == [str(p.parent.relative_to(folder)) for p in files],
                "queue",
            )
    tally = Counter()
    for p in files:
        k = str(p.parent.relative_to(folder))
        row = read(p.parent / meta)
        ident = read(p.parent / "record.json") if strong else row
        require(ident["key"] == k, "key")
        names = parse(p.read_text(), row["answers"].keys(), bound, fast)
        if "commands" in row:
            require(digest(p) == row["commands"], "sha")
        if "terms" in row:
            require(set(row["terms"]) == set(names), "terms")
        if batch == "explicit-last":
            require(k == "free/dev-238" and names == ["initial", "explicit"], "single")
        if "exit" in row:
            status = "timeout" if row["timeout"] else row["exit"]
            if row.get("single"):
                require(row["status"] == status, "single status")
        else:
            status = row["status"]
        if status:
            require(set(row["answers"].values()) == {"unknown"}, "adopted abnormal")
        tally["jobs"] += 1
        tally["windows"] += len(names)
        tally["abnormal"] += int(bool(status))
        tally["unknown"] += sum(x == "unknown" for x in row["answers"].values())
        logfile[batch + "/" + k] = {
            "commands": digest(p),
            "meta": digest(p.parent / meta),
            "status": status,
            "names": names,
        }
    return tally


def main(a):
    records = {}
    stats = {
        b: verify(a.root, b, records)
        for b in BATCHES
        if b != "explicit-last" or not a.partial
    }
    stats["all"] = sum(stats.values(), Counter())
    a.out.mkdir()
    write(a.out / "records.json", records)
    write(a.out / "counts.json", stats)
    print(stats["all"])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--partial", action="store_true")
    main(p.parse_args())
