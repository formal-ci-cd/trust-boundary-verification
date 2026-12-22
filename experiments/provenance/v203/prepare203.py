"""Materialize only the fixed inert inputs. No repository discovery."""

import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v187"), str(V / "v191")]
from evaluate import digest, dump, need, panel, read
from series import frozen, material, plan

PIN = "870554a93f7950446886cc5fcd82c716650eaa6e5d497163dec692a2d95645b7"


def series():
    data = plan()
    need(digest(frozen(data)) == PIN, "series")
    for k, r in data.items():
        files = material(*r["args"])
        need({n: digest(b) for n, b in files.items()} == r["files"], "files")
        yield k, files
    for k, files, *_ in panel():
        if k.startswith("v186-"):
            yield k, files


def prepare(d, audit=False):
    if not audit:
        d.mkdir()
        (d / "codeql").mkdir()
        (d / "zizmor").mkdir()
    rows = {}
    for k, f in series():
        h = digest(f["source.yml"] + b"\x00" + f["reader.yml"])[:16]
        p = d / "inputs" / "0" / h / ".github" / "workflows"
        if not audit:
            p.mkdir(parents=True)
        hashes = {}
        for n in ("source.yml", "reader.yml"):
            if not audit:
                (p / n).write_bytes(f[n])
            need((p / n).read_bytes() == f[n], k)
            hashes[n] = digest(f[n])
        need({v.name for v in p.iterdir()} == hashes.keys(), "files")
        rows[k] = {"hashes": hashes, "scanner": h}
    ids = {r["scanner"] for r in rows.values()}
    need(
        len(rows) == len(ids) == 1532
        and ids == {x.name for x in (d / "inputs/0").iterdir()},
        "registry",
    )
    if not audit:
        dump(d / "plan.json", rows)
    need(read((d / "plan.json").read_bytes()) == rows, "pin")
    return rows


if __name__ == "__main__":
    p = Path(sys.argv[1])
    print(
        len(prepare(p, "--audit" in sys.argv)), digest((p / "plan.json").read_bytes())
    )
