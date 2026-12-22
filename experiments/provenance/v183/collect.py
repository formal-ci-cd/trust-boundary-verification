"""Compact cross-platform, per-setting fingerprints. Synthetic evidence only."""

import hashlib
import json
import platform
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path


def sha(b):
    return hashlib.sha256(b).hexdigest()


def read(path):
    def unique(items):
        d = dict(items)
        if len(d) != len(items):
            raise ValueError("duplicate")
        return d

    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def require(cond, tag):
    if not cond:
        raise ValueError(tag)


def save(p, r):
    with p.open("x") as f:
        json.dump(r, f, indent=2, sort_keys=True)
        f.write("\n")


def indexed(d, b, mac):
    def root(n):
        return d / (f"provenance-v{n}" if mac else f"v{n}")

    groups = {}
    for version, sub, n in [
        (165, "", 1000),
        (178, "runs", 128),
        (179, "trials", 256),
        (180, "trials", 16),
        (181, "standard", 108),
    ]:
        r = root(version)
        folder = r / sub
        if version == 165:
            answers = read(r / "audited.json")
        elif version == 181:
            answers = read(r / "answers.json")
        else:
            answers = read(folder / "rows.json")["rows"]
        require(
            len(answers) == n
            and answers.keys() == {p.stem for p in folder.glob("*.zip")},
            version,
        )
        fingerprints = {}
        for k, row in answers.items():
            x = {}
            with zipfile.ZipFile(folder / (k + ".zip")) as z:
                for name in [
                    "source.yml",
                    "reader.yml",
                    "settings.json",
                    "pair.smv",
                    "pair.smv.map.json",
                    "query.smv",
                ]:
                    if name in z.namelist():
                        x[name] = sha(z.read(name))
            if version == 181:
                x["nested"] = sha((r / "nested" / k / "probe.smv").read_bytes())
            if "unknown" in row:
                x["unknown"] = row["unknown"]
            else:
                x["answers"] = row["answers"]
            fingerprints[k] = x
        groups[str(version)] = fingerprints
    branches = read((root(182) / "first" if mac else root(182)) / "rows.json")
    require(len(branches) == 40, "size")
    return {
        "groups": groups,
        "branches": branches,
        "os": platform.system(),
        "cpu": platform.machine(),
        "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
        "binary": sha(b.read_bytes()),
        "make": subprocess.check_output(["make", "--version"], text=True).splitlines()[
            0
        ],
        "python": platform.python_version(),
    }


def compare(a, b):
    out = {}
    for label in ("os", "cpu", "solver", "binary", "python", "make"):
        out[label] = [a[label], b[label]]
    require(a["groups"].keys() == b["groups"].keys(), "series")
    for name, g in a["groups"].items():
        h = b["groups"][name]
        require(g.keys() == h.keys(), name)
        both = [k for k in g if g[k].get("answers") and h[k].get("answers")]
        require(
            all(g[k]["answers"].keys() == h[k]["answers"].keys() for k in both), "keys"
        )
        required = {
            "answers",
            "pair.smv",
            "pair.smv.map.json",
            "reader.yml",
            "source.yml",
            "settings.json",
            "query.smv",
        }
        if name == "181":
            required.add("nested")
        require(
            all(
                record.keys() == required
                and all(type(x) is bool for x in record["answers"].values())
                for k in both
                for record in (g[k], h[k])
            ),
            "incomplete fingerprint",
        )
        out[name] = {
            "total": len(g),
            "both": len(both),
            "identical_models": sum(
                all(g[k][x] == h[k][x] for x in g[k] if x != "answers")
                and g[k].keys() == h[k].keys()
                for k in both
            ),
            "answers": sum(len(g[k]["answers"]) for k in both),
            "different": sum(
                sum(y != h[k]["answers"][t] for t, y in g[k]["answers"].items())
                for k in both
            ),
        }
    x, y = a["branches"], b["branches"]
    require(x.keys() == y.keys(), "keys")
    live = [k for k in x if "trace" in x[k] and "trace" in y[k]]

    def fork(r):
        return {
            k
            for k, z in r.items()
            if k.endswith("fork") and set(z.get("trace", {})) == {"old", "new"}
        }

    out["182"] = {
        "total": len(x),
        "both": len(live),
        "mac_forks": len(fork(x)),
        "linux_forks": len(fork(y)),
        "joint_forks": len(fork(x) & fork(y)),
        "identical_checkpoints": sum(x[k]["hash"] == y[k]["hash"] for k in live),
        "identical_targets": sum(
            x[k]["trace"].keys() == y[k]["trace"].keys() for k in live
        ),
        "identical_traces": sum(x[k]["trace"] == y[k]["trace"] for k in live),
    }
    return out


if __name__ == "__main__":
    action = sys.argv[1]
    args = list(map(Path, sys.argv[2:]))
    if action in ("mac", "linux"):
        root, binary, output = args
        save(output, indexed(root, binary, action == "mac"))
        print(sha(output.read_bytes()))
    elif action == "compare":
        left, right, output = args
        result = compare(read(left), read(right))
        if not output.exists():
            save(output, result)
        require(read(output) == result, "recount")
        print(result)
    else:
        raise ValueError(action)
