"""Account for every input, exact one-line initial restriction, trace and answer."""

import sys
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v165"))
from panel import NAMES, dump, load_index, need, read, sha

HEAD = b"INIT event_r1 = v776f726b666c6f775f72756e -> head_branch_r1 = head_branch_r0\n"


def compare(root):
    src = root / "sample"
    idx = load_index(src)
    meta = {}
    versions = []
    for version in ("before", "after"):
        d = root / version
        rows = read((d / "audited.json").read_bytes())
        need(rows.keys() == idx.keys() == {p.stem for p in d.glob("*.zip")}, version)
        versions.append(rows)
        meta[version] = [
            read((d / name).read_bytes()) for name in ("summary.json", "stages.json")
        ]
    by = defaultdict(Counter)
    changes = defaultdict(list)
    for k, t in idx.items():
        group = (
            "control"
            if t["control"]
            else "cache"
            if t["family"] == "cache"
            else "primary"
        )
        c = by[group]
        c["n"] += 1
        with (
            zipfile.ZipFile(root / "before" / (k + ".zip")) as l,
            zipfile.ZipFile(root / "after" / (k + ".zip")) as r,
        ):
            need(all(l.read(p) == r.read(p) for p in NAMES), k)
            for name in ("pair.smv", "query.smv", "pair.smv.map.json"):
                if name not in l.namelist() or name not in r.namelist():
                    changes["missing"].append([k, name])
                    continue
                x, y = l.read(name), r.read(name)
                if x == y:
                    c[name + "_identical"] += 1
                elif (
                    name.endswith(".smv")
                    and y.count(HEAD) == 1
                    and y.replace(HEAD, b"") == x
                ):
                    c[name + "_one_init"] += 1
                else:
                    changes["other"].append([k, name, sha(x), sha(y)])
        a, b = [v[k] for v in versions]
        if "unknown" in a or "unknown" in b:
            changes["unknown"].append([k, a.get("unknown"), b.get("unknown")])
            continue
        if a["diagnostics"] != b["diagnostics"]:
            changes["diagnostic"].append(k)
        for key in sorted(a["answers"].keys() | b["answers"].keys()):
            x, y = a["answers"].get(key), b["answers"].get(key)
            if x is None or y is None or x != y:
                changes["answers"].append([k, key, x, y])
            else:
                c["matching_answers"] += 1
        for key in a["traces"].keys() | b["traces"].keys():
            if key not in a["traces"] or key not in b["traces"]:
                changes["trace_keys"].append([k, key])
            else:
                c["trace_pairs"] += 1
                if a["traces"][key] != b["traces"][key]:
                    c["changed_trace_summaries"] += 1
    return {"groups": dict(by), "changes": dict(changes), "versions": meta}


if __name__ == "__main__":
    path = Path(sys.argv[1])
    out = compare(path)
    p = path / "comparison.json"
    if "--audit" not in sys.argv:
        dump(p, out)
    need(out == read(p.read_bytes()), "cached summary")
    print(out["groups"])
    print({k: len(v) for k, v in out["changes"].items()})
