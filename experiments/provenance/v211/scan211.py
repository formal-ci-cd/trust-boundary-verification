"""Collect warning signatures, preserving missing observations as missing."""

import json
import sys
from collections import Counter
from pathlib import Path

from contrast import compare
from design211 import prepare
from test211 import PIN, V, encode, plan, read, require, save, sha

sys.path.insert(0, str(V / "v203"))
from compare203 import alert

P = Path(__file__).parent


def collect(d):
    rows = prepare(d, True)
    require(sha(encode(rows)) == PIN, "plan")
    z = read((d / "zizmor.json").read_bytes())
    require(
        z["binary"] == read((V / "v203/signatures.json").read_bytes())["zizmor"]
        and z["runs"].keys() == {r["scanner"] for r in rows.values()},
        "zizmor",
    )
    names = {}
    ids = {}
    failed = {}
    for k, r in rows.items():
        row = {
            "scanner": r["scanner"],
            "hashes": {n: r["sha"][n] for n in ("reader.yml", "source.yml")},
        }
        try:
            v = alert(d, k, row, z)
        except (ValueError, IndexError, KeyError, OSError) as e:
            failed[k] = type(e).__name__
            continue
        h = sha(json.dumps(v, sort_keys=True).encode())[:16]
        require(names.setdefault(h, v) == v, "signature collision")
        ids[k] = h
    return {
        "signatures": names,
        "by_pair": ids,
        "failed": failed,
        "plan": PIN,
        "zizmor": z["binary"],
    }


def score(doc):
    t = compare(read((P / "observations.json").read_bytes()))
    ids, failed = doc["by_pair"], doc["failed"]
    require(
        set(ids) | set(failed) == plan().keys()
        and not set(ids) & set(failed)
        and doc["plan"] == PIN,
        "registry",
    )
    names = doc["signatures"]
    require(
        all(
            sha(json.dumps(v, sort_keys=True).encode())[:16] == h
            for h, v in names.items()
        ),
        "signatures",
    )
    c = Counter()
    for label in ids.values():
        for tool, obs in names[label].items():
            c[tool + "_flagged"] += bool(obs)
            c[tool + "_alerts"] += len(obs)
    for k in plan():
        if k[3] != "0":
            continue
        other = k[:3] + "1" + k[4:]
        if k not in ids or other not in ids:
            c["unscored"] += 1
            continue
        c["scored"] += 1
        same = ids[k] == ids[other]
        c["same"] += same
        for name in ["receipt_change", "branch_change", "same_P2_and_write"]:
            if [k, other] in t[name]:
                c[name] += 1
                c[name + "_same_alerts"] += same
    return c


if __name__ == "__main__":
    if len(sys.argv) > 1:
        doc = collect(Path(sys.argv[1]))
        if "--record" in sys.argv:
            save(P / "signatures.json", doc)
            save(P / "alerts.json", score(doc))
        require(doc == read((P / "signatures.json").read_bytes()), "archive")
    counts = score(read((P / "signatures.json").read_bytes()))
    require(counts == read((P / "alerts.json").read_bytes()), "summary")
    print(counts)
