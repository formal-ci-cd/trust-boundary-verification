"""Compare the two overwrite semantics where concurrent saves cannot occur."""

import shutil
import sys
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v191"))
from measure191 import PIN, count, dump, frozen, plan, read, require, sha, trial


def one(d, b, key, r, audit):
    out = {}
    for name, split in [("atomic", False), ("split", True)]:
        record = trial(d / name, b, key, r, audit, split=split)
        if "unknown" not in record:
            with zipfile.ZipFile(d / name / (key + ".zip")) as z:
                m = read(z.read("pair.smv.map.json"))
                v = r["args"][0]
                pending = {
                    f"artifact_pending_j0_s{len(v) + 2 + i}"
                    for i, x in enumerate(v)
                    if x in "RKTA" and split
                }
                require(m.get("split_artifact_overwrite", False) == split, "option")
                require(
                    {n for n in m["variables"] if n.startswith("artifact_pending_")}
                    == pending,
                    "phases",
                )
        out[name] = record
    return out


def main(d, b, workers, audit):
    ref = plan()
    require(sha(frozen(ref)) == PIN, "pin")
    if not audit:
        d.mkdir()
        for name in ("atomic", "split"):
            (d / name).mkdir()
    observed = {
        k: dict(zip(sorted(ref[k]["expected"]), [v == "1" for v in bits], strict=True))
        for k, bits in [
            line.split("\t")
            for line in (V / "v191/answers.tsv").read_text().splitlines()
        ]
    }
    require(observed.keys() == ref.keys(), "observations")
    data = {}
    with ThreadPoolExecutor(workers) as pool:
        ts = {pool.submit(one, d, b, k, r, audit): k for k, r in ref.items()}
        for i, f in enumerate(as_completed(ts), 1):
            data[ts[f]] = f.result()
            if i % 100 == 0 and not audit:
                print(i, flush=True)
    report = {
        "cases": len(data),
        "binary": sha(b.read_bytes()),
        "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
        "pin": PIN,
    }
    for mode in ["atomic", "split"]:
        report[mode] = count({k: v[mode] for k, v in data.items()}, ref)
    checks = Counter()
    wrong = {}
    for k, item in data.items():
        a, both = item["atomic"], item["split"]
        if "unknown" in a or "unknown" in both:
            checks["unknown"] += 1
            continue
        changed = a["smv"] != both["smv"]
        checks["smv_changed" if changed else "smv_same"] += 1
        if changed != bool(set(ref[k]["args"][0]) & set("RKTA")):
            wrong[k] = "phase not reflected"
        if a["answers"] != both["answers"] or a["answers"] != observed[k]:
            wrong[k] = "answers changed"
        checks["pairwise_properties"] += len(a["answers"])
        checks["different_positions"] += a["evidence"] != both["evidence"]
    report.update(comparison=checks, wrong=wrong)
    for name, body in [("rows", data), ("results", report)]:
        p = d / (name + ".json")
        if not audit:
            dump(p, body)
        require(read(p.read_bytes()) == body, "recount")
    print(checks, len(wrong))


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]).resolve(),
        int(sys.argv[3]),
        "--audit" in sys.argv,
    )
