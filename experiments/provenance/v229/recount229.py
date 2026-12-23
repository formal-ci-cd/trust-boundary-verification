"""Replay compact per-input truth tables. Archives remain outside Git."""

import hashlib
import json
import sys
import zipfile
from collections import Counter
from pathlib import Path

from endpoints229 import need, read, sha

P = Path(__file__).parent


def store(path, value):
    with path.open("x") as f:
        json.dump(value, f, indent=2, sort_keys=True)
        f.write("\n")


def export(d, files):
    # Record column names next to bit strings, and hash the full per-run metadata.
    keys = sorted(files)
    need(len(keys) == 925, "inputs")
    header = None
    packed = {}
    for key in keys:
        r = files[key]
        entries = r.get("modes", {"main": r})
        values = {}
        for mode, record in entries.items():
            a = record["answers"]
            need(
                record.get("exit", record.get("code")) == 0
                and "unknown" not in record
                and all(type(x) is bool for x in a.values()),
                key,
            )
            if header is None:
                header = sorted(a)
            need(header == sorted(a), key)
            values[mode] = "".join(str(int(a[q])) for q in header)
        labels = [r["family"], r["no_cancel"]] if "family" in r else [r["extra"]]
        packed[key] = [
            labels,
            values,
            sha(json.dumps(r, sort_keys=True, separators=(",", ":")).encode()),
        ]
    with (d / "rows.jsonl").open("x") as f:
        for line in [header, *[[k, *v] for k, v in packed.items()]]:
            print(json.dumps(line, separators=(",", ":")), file=f)


def unpack(d):
    header, *lines = (d / "rows.jsonl").read_bytes().splitlines()
    cols = read(header)
    need(len(set(cols)) == len(cols) and len(lines) == 925, "shape")
    data = {}
    for line in lines:
        k, meta, states, digest = read(line)
        need(len(k) == len(digest) == 64 and k not in data, "id")
        record = {}
        for mode, bits in states.items():
            need(set(bits) <= set("01"), k)
            record[mode] = dict(zip(cols, [b == "1" for b in bits], strict=True))
        data[k] = (meta, record)
    return data


def score(rows):
    overall = {}
    for (family, noc), states in rows.values():
        a = states["main"]
        need(len(a) == 29 and set(states) == {"main"} and type(noc) is bool, "shape")
        for g in [family] + ([] if family == "control" else ["primary"]):
            c = overall.setdefault(g, Counter())
            c["n"] += 1
            c.update(a)
            for x in ("p_rz", "ry_rz", "p_tz", "p_neg"):
                c["different_" + x] += a["fork_" + x] != a["fork_y_z"]
    return overall


def hashes(root):
    names = [
        "source.yml",
        "reader.yml",
        "settings.json",
        "pair.smv",
        "pair.smv.map.json",
        "query.smv",
    ]
    out = {name: hashlib.sha256() for name in names}
    paths = sorted(root.glob("*.zip"))
    need(len(paths) == 1000, "panels")
    for p in paths:
        with zipfile.ZipFile(p) as z:
            for name in names:
                out[name].update(
                    p.stem.encode() + hashlib.sha256(z.read(name)).digest()
                )
    return {k: h.hexdigest() for k, h in out.items()}


def compare(old, current):
    a = read((old / "audited.json").read_bytes())
    b = read((current / "audited.json").read_bytes())
    need(a.keys() == b.keys() and len(a) == 1000, "inventory")
    changes = Counter()
    for k, u in a.items():
        v = b[k]
        need(
            u["answers"] == v["answers"]
            and u["diagnostics"] == v["diagnostics"]
            and u["traces"].keys() == v["traces"].keys(),
            k,
        )
        changes["answers"] += len(v["answers"])
        changes["traces"] += len(u["traces"])
        changes["changed_rows"] += u["traces"] != v["traces"]
        for t, left in u["traces"].items():
            right = v["traces"][t]
            if left == right:
                continue
            [l] = left
            [r] = right
            changes["changed_traces"] += 1
            need(l[3] == r[3], k)
            changes[
                "different_object"
                if l[1] != r[1]
                else "different_route"
                if l[0] != r[0]
                else "different_position"
            ] += 1
    return {
        "old": read((old / "meta.json").read_bytes()),
        "new": read((current / "summary.json").read_bytes()),
        "panel": hashes(old),
        "comparison": changes,
    }


if __name__ == "__main__":
    if "--record" in sys.argv:
        old, current, results = map(Path, sys.argv[1:4])
        export(P, read(results.read_bytes()))
        store(P / "replication.json", compare(old, current))
        store(P / "summary.json", score(unpack(P)))
    if "--hashes" in sys.argv:
        need(
            hashes(Path(sys.argv[1]))
            == read((P / "replication.json").read_bytes())["panel"],
            "hashes",
        )
    result = score(unpack(P))
    need(result == read((P / "summary.json").read_bytes()), "recount")
    print(result["primary"])
