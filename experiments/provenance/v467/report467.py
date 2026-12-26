"""Decode archived measurements by input identity; recompute contrasts without using expected bits."""

import gzip
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v464"))
from check464 import legacy
from inputs464 import key, settings
from measure467 import REG, TOOLS, D, encode, panel, read, require, sha

FULL_PIN = "a8a60558a8410eb5e482da5b1bc57ea248e6de5c193db2f1d88643e6bcb2e530"


def package(root, stage):
    info = read((root / stage / "report.json").read_bytes())
    h = sha256()
    packed = []
    elapsed = []
    memory = []
    with gzip.open(root / stage / "ledger.jsonl.gz") as stream:
        for line in stream:
            h.update(line)
            r = read(line)
            require(r[1] == "ok" and len(r) == 10, r)
            packed.append([r[0], r[2], r[3], r[7]])
            elapsed.append(r[8])
            memory.append(r[9])
    require(h.hexdigest() == info["ledger"], "raw")
    require(not info["issues"], "disagreements need separate analysis")
    info["max_verification_ms"] = max(elapsed)
    info["max_rss"] = max(memory)
    info["compressed_rows_sha"] = sha(encode(packed))
    with (D / f"{stage}.json.gz").open("xb") as o:
        o.write(gzip.compress(encode({"info": info, "rows": packed}), mtime=0))


def collect():
    independent = read(gzip.decompress((D / "enumeration.json.gz").read_bytes()))
    require(sha(encode(independent)) == FULL_PIN, "independent")
    pilot = read((D.parent / "v465/independent465.json").read_bytes())
    require(
        len(pilot) == 129 and all(independent[k] == v for k, v in pilot.items()),
        "pilot",
    )
    forecast = read((D.parent / "v464/registered.json").read_bytes())
    actual = {}
    identities = {}
    counters = Counter()
    for stage in ("pilot", "rest"):
        doc = read(gzip.decompress((D / f"{stage}.json.gz").read_bytes()))
        rows = doc["rows"]
        info = doc["info"]
        digest = sha256()
        totals = Counter()
        require(
            info["registration"] == REG
            and info["stage"] == stage
            and info["tools"] == TOOLS
            and sha(encode(rows)) == info["compressed_rows_sha"]
            and not info["issues"],
            "version",
        )
        for (name, bits, model, n), spec in zip(rows, panel(stage), strict=True):
            require(
                name == key(*spec)
                and name not in actual
                and len(bits) == 57
                and set(bits) <= {"1", "0"}
                and n >= 99
                and len(bytes.fromhex(model)) == 32,
                name,
            )
            actual[name] = bits
            require(identities.setdefault(model, bits) == bits, "duplicate")
            digest.update(encode([name, bits]))
            totals.update(rows=1, answers=n, compared=57)
        require(
            digest.hexdigest() == info["actual"] == forecast["sha256"][stage]
            and totals == info["counts"],
            "counts",
        )
        counters.update(totals)
    require(actual == independent, "enumeration")
    return actual, identities, counters


def combos(rows):
    reduced = {v: legacy(v) for v in set(rows.values())}
    counts = Counter()
    for shape, modes, split, delete, fixed, reader, token in settings():
        name = key(shape, modes, split, delete, fixed, reader, token)

        def compare(kind, a, b, rows=rows):
            x, y = rows[a], rows[b]
            counts[kind + "_pairs"] += 1
            counts[kind + "_all"] += x != y
            counts[kind + "_standard"] += x[2] != y[2]
            if x[2] != y[2]:
                counts[kind + ("_gains" if y[2] == "1" else "_losses")] += 1
            counts[kind + "_aggregate"] += x[:3] != y[:3]
            counts[kind + "_legacy"] += reduced[x] != reduced[y]

        if split == "0" and modes != "NNN":
            compare("split", name, key(shape, modes, "1", delete, fixed, reader, token))
        if shape.startswith("middle"):
            strict = name.replace("middle", "ancestor", 1)
            compare("ancestors", name, strict)
            compare("closure", strict, name.replace("middle", "wired", 1))
    return dict(counts)


def summarize():
    actual, models, totals = collect()

    def flags(rows):
        return dict(Counter(v[:3] for v in rows))

    return {
        "totals": dict(totals),
        "models": len(models),
        "profiles": len(set(actual.values())),
        "settings": flags(actual.values()),
        "unique": flags(models.values()),
        "contrasts": combos(actual),
    }


if __name__ == "__main__":
    if len(sys.argv) > 1:
        root = Path(sys.argv[1])
        for stage in ("pilot", "rest"):
            package(root, stage)
        with (D / "counts.json").open("xb") as o:
            o.write(encode(summarize()))
    observed = summarize()
    require(observed == read((D / "counts.json").read_bytes()), "stored counts")
    print(observed)
