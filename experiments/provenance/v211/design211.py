"""An independent control dependency: no overwrites and exactly one target save."""

import sys
from itertools import product
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v193"))
from reference import encode, files, require, save, sha


def generate(a, b, same, gate, write, strip=False):
    ops = "N" if strip else "N" + a + b
    y = files(ops, gate)
    if not strip:
        parts = y["source.yml"].split(b"name: bundle")
        require(len(parts) == 4, "three objects")
        y["source.yml"] = (
            parts[0]
            + b"name: bundle"
            + parts[1]
            + b"name: report-a"
            + parts[2]
            + (b"name: report-a" if same else b"name: report-b")
            + parts[3]
        )
    if write:
        y["reader.yml"] = y["reader.yml"].replace(b"contents: read", b"contents: write")
    require(
        y["source.yml"].count(b"name: bundle") == 1
        and y["reader.yml"].count(b"name: bundle") == 1
        and b"overwrite: true" not in y["source.yml"],
        "target",
    )
    return y


def outcome(a, b, same, gate, write, order):
    # The later writer loses only in the equal-name control.
    options = [a, b] if order == "free" else [b] if order == "ab" else [a]
    conclusions = {
        "failure" if same and later == "N" else "success" for later in options
    }
    decisions = {gate == "all" or gate == v for v in conclusions}
    can = True in decisions
    skip = False in decisions
    return {
        "stored": True,
        "received": can,
        "write": can and write,
        "skipped": skip,
        "passes": "success" in conclusions,
        "fails": "failure" in conclusions,
        "ready": True,
        "later": True,
        "retained": True,
        "loss": False,
        "through": can,
        "without": skip,
        "mixed": can and skip,
        "decided": False,
        "wrong_origin": False,
    }


def plan():
    out = {}
    for a, b, same, gate, write in product(
        "NC", "NC", [False, True], ["all", "success", "failure"], [False, True]
    ):
        args = [a, b, same, gate, write]
        src = generate(*args)
        baseline = generate(*args, strip=True)
        key = f"{a}{b}-{int(same)}-{gate}-{int(write)}"

        def hashes(src):
            return {n: sha(blob) for n, blob in src.items()}

        out[key] = {
            "args": args,
            "sha": hashes(src),
            "baseline": hashes(baseline),
            "scanner": sha(src["source.yml"] + b"\0" + src["reader.yml"])[:16],
            "expected": {
                order: outcome(*args, order) for order in ("free", "ab", "ba")
            },
        }
    require(len(out) == len({r["scanner"] for r in out.values()}) == 48, "panel")
    require(
        len({r["baseline"]["source.yml"] for r in out.values()}) == 1, "baseline source"
    )
    return out


def prepare(d, audit):
    rows = plan()
    if not audit:
        d.mkdir()
        for name in ["codeql", "zizmor"]:
            (d / name).mkdir()
        save(d / "plan.json", rows)
    require((d / "plan.json").read_bytes() == encode(rows), "pinned input")
    for k, r in rows.items():
        folder = d / "inputs/0" / r["scanner"] / ".github/workflows"
        if not audit:
            folder.mkdir(parents=True)
        src = generate(*r["args"])
        for f in ("source.yml", "reader.yml"):
            if not audit:
                (folder / f).write_bytes(src[f])
            require((folder / f).read_bytes() == src[f], k)
        require(
            {p.name for p in folder.iterdir()} == {"source.yml", "reader.yml"}, "files"
        )
    require(
        {p.name for p in (d / "inputs/0").iterdir()}
        == {r["scanner"] for r in rows.values()},
        "inputs",
    )
    return rows


if __name__ == "__main__":
    rows = (
        prepare(Path(sys.argv[1]), "--audit" in sys.argv)
        if len(sys.argv) > 1
        else plan()
    )
    print(len(rows), sha(encode(rows)))
    for k in ["received", "write", "mixed"]:
        print(
            k,
            sum(x["expected"]["free"][k] for x in rows.values()),
            sum(
                r["expected"]["free"][k]
                != rows[a[:3] + "0" + a[4:]]["expected"]["free"][k]
                for a, r in rows.items()
                if a[3] == "1"
            ),
        )
