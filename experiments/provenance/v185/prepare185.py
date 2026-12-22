"""Materialize all of the precommitted v181 free-head synthetic inputs."""

import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v181"))
from check181 import PIN
from design181 import digest, dump, generate, need, plan


def prepare(d, audit=False):
    rows = plan()
    if not audit:
        d.mkdir()
        dump(d / "plan.json", rows)
        for sub in ["codeql", "zizmor"]:
            (d / sub).mkdir()
    need(digest((d / "plan.json").read_bytes()) == PIN, "plan")
    out = {}
    for k, r in rows.items():
        if not k.endswith("-free"):
            continue
        files = generate(*r["params"])
        name = digest(files["source.yml"] + b"\0" + files["reader.yml"])[:16]
        folder = d / "inputs/0" / name / ".github/workflows"
        if not audit:
            folder.mkdir(parents=True)
        hashes = {}
        for n in ["source.yml", "reader.yml"]:
            if not audit:
                (folder / n).write_bytes(files[n])
            hashes[n] = digest((folder / n).read_bytes())
            need(hashes[n] == r["files"][n], k)
        need(set(hashes) == {p.name for p in folder.iterdir()}, "names")
        out[k] = {
            "scanner": name,
            "hashes": hashes,
            "dimensions": r["params"][:-1],
            "expected": r["expected"],
        }
    need(len(out) == len({r["scanner"] for r in out.values()}) == 36, "panel")
    return out


if __name__ == "__main__":
    prepare(Path(sys.argv[1]), "--audit" in sys.argv)
