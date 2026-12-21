"""Run only the preregistered artificial gate and conclusion combinations."""

import shutil
import sys
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v165"))
from panel import dump, inputs, need, one, read, sha
from score import inspect

PIN = "9076665820accbd66c32b16983766def95321f87c26905888f4560643137f1f2"


CHAIN = "a73c7ab3ed6a98a402ea6a0fe5e77d290df4571ddf50e4947d42296516e22f6c"


def main(src, d, b, audit):
    pin = CHAIN if "--chain" in sys.argv else PIN
    blob = (src / "index.json").read_bytes()
    need(sha(blob) == pin, "pin")
    idx = read(blob)
    meta = {
        "pin": pin,
        "binary": sha(b.read_bytes()),
        "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
    }
    if not audit:
        d.mkdir()
        with ThreadPoolExecutor(4) as pool:
            hashes = dict(
                zip(
                    idx, pool.map(lambda k: one(src, d, b, k, idx[k]), idx), strict=True
                )
            )
        dump(d / "archives.json", {"meta": meta, "hashes": hashes})
    data = read((d / "archives.json").read_bytes())
    need(
        data["meta"] == meta
        and data["hashes"].keys() == idx.keys() == {p.stem for p in d.glob("*.zip")},
        "cohort",
    )
    groups = {}
    mismatch = []
    unknown = {}
    rows = {}
    for k, r in idx.items():
        path = d / (k + ".zip")
        need(sha(path.read_bytes()) == data["hashes"][k], k)
        rule = r["parameters"][2]
        c = groups.setdefault(rule, Counter())
        c["n"] += 1
        with zipfile.ZipFile(path) as z:
            try:
                row = inspect(z, inputs(src, k, r), r)
            except (ValueError, KeyError) as e:
                row = {"unknown": str(e)}
        rows[k] = row
        if "unknown" in row:
            unknown[k] = row["unknown"]
            continue
        ans = row["answers"]
        for name in ["start", "save", "p2", "write"]:
            c[name] += ans[name]
            c["expected_" + name] += r["expected"][name]
        if pin == CHAIN:
            done, gate, bridge, _, expected, _ = r["parameters"]
            local = done == expected and bridge == "force_fail"
            broad = done == expected and (bridge == "force_fail" or gate == "failure")
            c["local_fn"] += ans["p2"] and not local
            c["local_fp"] += not ans["p2"] and local
            c["broad_fn"] += ans["p2"] and not broad
            c["broad_fp"] += not ans["p2"] and broad
        if ans != r["expected"]:
            mismatch.append(k)
    result = {"meta": meta, "groups": groups, "mismatch": mismatch, "unknown": unknown}
    for filename, x in [("rows.json", rows), ("results.json", result)]:
        if not audit:
            dump(d / filename, x)
        need(x == read((d / filename).read_bytes()), filename)
    print("mismatch", mismatch, "unknown", len(unknown), groups)


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]),
        Path(sys.argv[3]).resolve(),
        "--audit" in sys.argv,
    )
