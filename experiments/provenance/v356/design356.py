"""Bind v340 and v343 observations to fixed pairs of inert workflow files."""

import json
import sys
from collections import Counter
from itertools import combinations
from pathlib import Path

HERE = Path(__file__).resolve().parent
V = HERE.parent
sys.path.insert(0, str(V / "v340"))
from reference340 import digest, encode, inputs, registry

NAMES = ("source.yml", "reader.yml")
PIN340 = "d64f074a30d945a2068e04d3acd57b362ae30b55547940ab165a080b707664ec"
RESULT340 = "23aa8d1e058bab77303268ae8189afaf6a7c73e442b9d87ae81b789fc7fb1705"
RESULT343 = "2368e16fba7ea1124d307ba7659bb109ef43b41e4dde732d95e726f285b0e17a"
ZIZMOR = "04a7c30003b740ec295fe81cbd1b2f0c6fa02839f10fa715ad64c70e930ae471"
EXAMPLES = ("011101", "010101", "110101")
PIN = "8fa9a18ea8da8f4fd26d188c6058bd484473d06e85ae4cade30c83f5c53546d8"


def need(ok, key):
    if not ok:
        raise ValueError(key)


def read(b):
    def unique(pairs):
        d = dict(pairs)
        need(len(d) == len(pairs), "duplicate key")
        return d

    return json.loads(b, object_pairs_hook=unique)


def registered(n, stamp):
    raw = (V / f"v{n}/results.json").read_bytes()
    need(digest(raw) == stamp, n)
    return read(raw)


def workflows(key):
    return inputs(tuple(map(int, key)))


def design():
    rubric = registry()
    old = registered(340, RESULT340)
    classes = registered(343, RESULT343)["groups"]
    need(
        digest(encode(rubric)) == PIN340 == old["pin"]
        and old["rows"].keys() == rubric.keys(),
        "v340",
    )
    rows = {}
    for k, rec in old["rows"].items():
        f = workflows(k)
        need({n: digest(b) for n, b in f.items()} == rubric[k]["inputs"], k)
        v = rec["observation"]
        a = v["answers"]
        need(
            v["exit"] == 0
            and not v["timeout"]
            and not v["errors"]
            and "unknown" not in v,
            k,
        )
        need(all(type(x) is int for x in a.values()) and a == rubric[k]["expected"], k)
        b, y, z, stuck = (
            a["no_boundary_outcome_saved_entry_" + t]
            for t in ("branch", "only_yes", "only_no", "stuck")
        )
        need(not stuck and (b or y or z), k)
        entry = "none" if not b else "mixed" if y or z else "all"
        rows[k] = {
            "scanner": digest(b"\0".join(f[n] for n in NAMES))[:16],
            "hashes": {n: digest(f[n]) for n in NAMES},
            "settings": digest(f["settings.json"]),
            "main": a["no_pr_artifact_boundary"],
            "entry": entry,
            "branch": b,
            "only_yes": y,
            "only_no": z,
            "success": a["to_success"],
            "failure": a["to_failure"],
        }
    for n, size in zip(NAMES, (16, 4), strict=True):
        need(len({x["hashes"][n] for x in rows.values()}) == size, n)
    need(
        len(rows) == len({x["scanner"] for x in rows.values()}) == 64
        and len({x["settings"] for x in rows.values()}) == 1,
        "panel",
    )
    ids = {}
    for group in classes.values():
        for k, label in group["entry_branch"].items():
            need(rows[k]["entry"] == label, k)
        for i, j, line in group["adjacent_yaml_changes"]:
            ids[(i, j)] = line
    need(len(ids) == 16, "v343")
    need(digest(encode(rows)) == PIN, "registered comparison")
    return rows, ids


def contrasts(rows, ids):
    for i, j in combinations(sorted(rows), 2):
        a, b = rows[i], rows[j]
        bits = [n for n, (x, y) in enumerate(zip(i, j, strict=True)) if x != y]
        groups = ["all"]
        if i[:4] == j[:4]:
            groups.append("all_rights_only")
        if len(bits) == 1:
            changed = [
                (n, pos)
                for n in NAMES
                for pos, (l, r) in enumerate(
                    zip(
                        workflows(i)[n].splitlines(),
                        workflows(j)[n].splitlines(),
                        strict=True,
                    ),
                    1,
                )
                if l != r
            ]
            need(len(changed) == 1, (i, j))
            groups.extend(["one_line", "sender" if bits[0] < 4 else "rights"])
            if (i, j) in ids:
                need(
                    changed == [("source.yml", ids[(i, j)])]
                    and a["entry"] != b["entry"],
                    (i, j),
                )
                groups.append("v343")
        for group in groups:
            yield group, i, j
            if a["main"] != b["main"]:
                yield group + "_main_flip", i, j


def check(rows, ids):
    n = Counter(g for g, _, _ in contrasts(rows, ids))
    need(
        n
        == {
            "all": 2016,
            "all_main_flip": 960,
            "one_line": 192,
            "one_line_main_flip": 48,
            "sender": 128,
            "sender_main_flip": 16,
            "rights": 64,
            "rights_main_flip": 32,
            "all_rights_only": 96,
            "all_rights_only_main_flip": 56,
            "v343": 16,
        },
        dict(n),
    )
    return dict(n)


def prepare(d, audit=False):
    rows, ids = design()
    check(rows, ids)
    need(
        d.resolve().parent == HERE
        and d.name.startswith("local-")
        and not d.is_symlink(),
        "trial path",
    )
    if not audit:
        d.mkdir()
        for label in ("codeql", "zizmor"):
            (d / label).mkdir()
    root = d / "inputs" / "0"
    for key, record in rows.items():
        wf = root / record["scanner"] / ".github/workflows"
        f = workflows(key)
        if not audit:
            wf.mkdir(parents=True)
            for n in NAMES:
                with (wf / n).open("xb") as out:
                    out.write(f[n])
        need({p.name for p in wf.iterdir()} == set(NAMES), key)
        need(all((wf / n).read_bytes() == f[n] for n in NAMES), key)
    need(
        {x.name for x in root.iterdir()} == {r["scanner"] for r in rows.values()},
        "scanner files",
    )
    return rows


if __name__ == "__main__":
    if len(sys.argv) == 1:
        panel, pairs = design()
        print("registration", digest(encode(panel)), check(panel, pairs))
    else:
        need(digest(Path(".tools/bin/zizmor").read_bytes()) == ZIZMOR, "zizmor")
        need(
            digest((V / "v6/codeql.sh").read_bytes())
            == "c06c3eb28d8185e0a2a6fbce0e1c4ba7797a3b1468d53db5f6489dcdd6839614",
            "codeql driver",
        )
        need(
            digest((V / "v6/static_cases.py").read_bytes())
            == "930fcc4f6a1a233b73afb9465dc2b242fcac10636e6f7367b22a4dd58911ef35",
            "zizmor driver",
        )
        print(len(prepare(Path(sys.argv[1]), "--audit" in sys.argv)))
