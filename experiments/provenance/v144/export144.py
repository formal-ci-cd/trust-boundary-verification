"""Deterministic, de-duplicated export; no previous private workspace or absolute paths."""

from pathlib import Path
from collections import Counter, defaultdict
import sys, json, csv, hashlib, io, zipfile

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v131"))
from score131 import PINS, LEVELS, require, read, emit, digest, profile


def sha(x):
    return hashlib.sha256(x).hexdigest()


def table(rows):
    f = io.StringIO(newline="")
    w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return f.getvalue().encode("utf-8-sig")


def label(values):
    return {
        frozenset(["0"]): "none",
        frozenset(["1"]): "all",
        frozenset(["0", "1"]): "mixed",
    }[frozenset(values)]


def summarize(group, i):
    config = defaultdict(set)
    site = defaultdict(set)
    for row in group:
        config[row["scenario"]].add(row[i])
        site[row["options"]].add(row[i])
    effects = [
        name
        for name, d in [("settings", site), ("target", config)]
        if any(len(x) > 1 for x in d.values())
    ]
    result = label(row[i] for row in group)
    return result, "+".join(effects) or ("joint" if result == "mixed" else "constant")


def archive(payload):
    manifest = {k: sha(v) for k, v in payload.items()}
    payload["manifest.json"] = (
        json.dumps(manifest, sort_keys=True, indent=2) + "\n"
    ).encode()
    f = io.BytesIO()
    with zipfile.ZipFile(f, "w") as z:
        for path, data in sorted(payload.items()):
            info = zipfile.ZipInfo(path, date_time=(2026, 12, 21, 0, 0, 0))
            info.external_attr = 0o100644 << 16
            z.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=8)
    return f.getvalue()


def bundle(s):
    tab = s / "present/rows.json"
    ref = read(s / "summary.json")["present"]
    require(
        digest(s / "present.json") == PINS["present"] and digest(tab) == ref["rows"],
        "source",
    )
    r = read(tab)
    plan = read(s / "present.json")
    require(r.keys() == plan.keys(), "table")
    blobs = {}
    observed = {}
    runs = []
    records = []
    pairs = defaultdict(list)
    for k, t in sorted(plan.items()):
        if t["setting"] == "off":
            continue
        names = {}
        for role, path in [
            ("source", "source.yml"),
            ("reader", "reader.yml"),
            ("settings", "settings.json"),
        ]:
            f = s / "present" / k / path
            raw = f.read_bytes()
            uid = sha(raw)
            require(uid == t["files"][path], "bytes")
            dest = "inputs/" + role + "/" + uid[:16] + f.suffix
            require(blobs.setdefault(dest, raw) == raw, "collision")
            names[role] = dest
        pair = sha((names["source"] + " " + names["reader"]).encode())[:16]
        scenario = sha((pair + " " + names["settings"]).encode())[:16]
        opts = json.dumps(
            t["opts"] + ["--trace-pr-placement", "stages"], separators=(",", ":")
        )
        key = sha((scenario + " " + opts).encode())[:16]
        values = profile(r[k])
        require(
            values != "unknown" and values in ("0000", "1000", "1100", "1110", "1111"),
            "answers",
        )
        row = dict(
            observation="o" + key,
            pair="p" + pair,
            scenario="s" + scenario,
            **names,
            media="Cache" if t["setting"] == "cache" else "Artifact",
            generator="opaque" if t["opaque"] else "explicit",
            options=opts,
            **dict(zip(LEVELS, values)),
            smv_sha256=r[k]["model"],
            map_sha256=r[k]["mapping"],
        )
        runs.append(dict(original=k, observation="o" + key, series=t["section"]))
        if key in observed:
            require(observed[key] == row, "duplicate observation")
        else:
            observed[key] = row
            records.append(row)
            pairs[row["pair"]].append(row)
    index = []
    for k, rows in sorted(pairs.items()):
        require(len(set((r["source"], r["reader"]) for r in rows)) == 1, "pair")
        x = rows[0]
        placed, cause = summarize(rows, "placed")
        write, other = summarize(rows, "write")
        index.append(
            dict(
                pair=k,
                source=x["source"],
                reader=x["reader"],
                media=x["media"],
                observations=len(rows),
                scenarios=len({r["scenario"] for r in rows}),
                placed=placed,
                placement_variation=cause,
                write=write,
                write_variation=other,
            )
        )
    stats = dict(
        files=len(blobs),
        runs=len(runs),
        observations=len(records),
        pairs=len(index),
        scenarios=len({r["scenario"] for r in records}),
        placed=Counter(x["placed"] for x in index),
        write=Counter(x["write"] for x in index),
        variation=Counter(x["placement_variation"] for x in index),
        subjects=Counter("".join(x[k] for k in LEVELS) for x in records),
    )
    require(
        (len(blobs), len(runs), len(records), len(index), stats["scenarios"])
        == (290, 7200, 6688, 2192, 4960),
        "denominators",
    )
    blobs.update(
        {
            "README.md": Path(__file__).with_name("DATASET.md").read_bytes(),
            "runs.csv": table(runs),
            "pairs.csv": table(index),
            "observations.csv": table(records),
        }
    )
    return archive(blobs), stats


def main(a, b, dest=None):
    paired = dest is not None
    if paired:
        require(
            a.resolve() != b.resolve()
            and digest(a / "present/rows.json") != digest(b / "present/rows.json"),
            "two distinct trial logs required",
        )
    else:
        dest = b
    left, stats = bundle(a)
    if paired:
        right, second = bundle(b)
        require(stats == second and left == right, "independent replication")
    published = read(Path(__file__).with_name("summary.json"))
    require(
        sha(left) == published["zip_sha256"], "archive differs from published version"
    )
    out = dest / "synthetic-pr-placement.zip"
    if not out.exists():
        with out.open("xb") as f:
            f.write(left)
    require(out.read_bytes() == left, "archive")
    emit(
        dest / "summary.json",
        dict(**stats, zip_sha256=sha(left), replica_identical=True if paired else None),
    )
    print(stats, sha(left))


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
