"""Recheck the published origin latches for the fixed inputs. No network or Actions."""

import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from panel311 import V, digest, encode, need, panel, workflows

sys.path.insert(0, str(V / "v306"))
from check306 import dump, one, read


V312 = "2835fe0fde99ebcdc5dc2914b5829164c12be2fed383c47a1534a2490f8c8279"


def main(dest, binary, audit, integrated):
    design = panel()
    need((V / "v311/registry.json").read_bytes() == encode(design), "registry")

    def stamp():
        return [digest(p.read_bytes()) for p in [binary, Path(shutil.which("NuSMV"))]]

    original = read((V / "v306/after.json").read_bytes())
    tools = stamp()
    if integrated:
        original = read((V / "v311/observed.json").read_bytes())
        original["tools"][0] = V312
    need(original["tools"] == tools, "version")
    if not audit:
        dest.mkdir()
    with ThreadPoolExecutor(4) as pool:
        jobs = {
            k: pool.submit(one, dest, binary, k, files, audit)
            for k, files, _ in workflows()
        }
        rows = {k: future.result() for k, future in jobs.items()}
    need(tools == stamp() and rows.keys() == design.keys(), "coverage")
    data = {"tools": tools, "registry": digest(encode(design)), "rows": rows}
    if not audit:
        dump(dest / "observed.json", data)
    need(data == read((dest / "observed.json").read_bytes()), "replay")
    for k, r in original["rows"].items():
        need(r == rows[k], k)
    print(len(rows), Counter(tuple(v.get("diagnostics", [])) for v in rows.values()))
    print([k for k, r in rows.items() if r.get("values") != design[k]["expected"]])


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    main(
        Path(sys.argv[1]).resolve(),
        Path(sys.argv[2]).resolve(strict=True),
        "--audit" in sys.argv,
        "--v312" in sys.argv,
    )
