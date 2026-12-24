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


def main(dest, binary, audit):
    design = panel()
    need((V / "v311/registry.json").read_bytes() == encode(design), "registry")

    def stamp():
        return [digest(p.read_bytes()) for p in [binary, Path(shutil.which("NuSMV"))]]

    original = read((V / "v306/after.json").read_bytes())
    tools = stamp()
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
    for k, r in original["rows"].items():
        need(r == rows[k], k)
    data = {"tools": tools, "registry": digest(encode(design)), "rows": rows}
    if not audit:
        dump(dest / "observed.json", data)
    need(data == read((dest / "observed.json").read_bytes()), "replay")
    print(len(rows), Counter(tuple(v.get("diagnostics", [])) for v in rows.values()))
    print([k for k, r in rows.items() if r.get("values") != design[k]["expected"]])


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    main(
        Path(sys.argv[1]).resolve(),
        Path(sys.argv[2]).resolve(strict=True),
        "--audit" in sys.argv,
    )
