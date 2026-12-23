"""Check the four-writer partition and a second labelling in each nontrivial orbit."""

import resource
import shutil
import sys
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from design280 import bits, encode, panel, permute, policies, render, require, sha
from routes247 import dump, one, read

PIN = "92f80addb8c89730dcda1704279aca615cc7e4debbb9b7796a53b5def64f481e"


def trial(dest, b, key, spec, audit):
    mask, modes, split = spec["args"]
    files = render(mask, modes, split)
    require({k: sha(v) for k, v in files.items()} == spec["sha"], key)
    out = one(
        dest, b, (key, files, list(zip(policies(), spec["ref"], strict=True))), audit
    )
    with zipfile.ZipFile(dest / (key + ".zip")) as z:
        require(not z.testzip(), key)
        m = read(z.read("pair.smv.map.json"))
        require(
            len(m["ir"]["jobs"]) == 6
            and len(m["objects"]) == 4
            and len(m["object_receipts"]) == 8
            and m.get("split_artifact_overwrite", False) == split,
            key,
        )
        pending = {s for s in m["variables"] if s.startswith("artifact_pending_j")}
        require(
            pending
            == {
                f"artifact_pending_j{i}_s1"
                for i, kind in enumerate(modes)
                if split and kind >= 3
            },
            (key, pending),
        )
    record = {k: out[k] for k in ("model", "probe", "log", "ms")}
    if "unknown" in out:
        return {**record, "unknown": out["unknown"]}
    return {
        **record,
        "answers": [bits(row) for row in out["answers"]],
        "aggregate": bits(out["aggregate"]),
    }


def score(ref, answers, pilot=False):
    require(answers.keys() == ref.keys(), "inventory")
    summary = Counter()
    failed = []
    changed = []
    for k, r in ref.items():
        out = answers[k]
        if "unknown" in out:
            failed.append(k)
            continue
        if out["answers"] != r["ref"]:
            changed.append(k)
        require(
            len(out["answers"]) == 8
            and all(len(v) == 13 and not set(v) - {"0", "1"} for v in out["answers"]),
            k,
        )
        for i in range(3):
            require(
                (out["aggregate"][i] == "1")
                == any(v[i] == "1" for v in out["answers"]),
                k,
            )
        if r["control"]:
            primary = r["representative"] + k[-2:]
            if primary in answers and "answers" in answers[primary]:
                require(
                    permute(answers[primary]["answers"], r["rename"]) == out["answers"],
                    (primary, k),
                )
                summary["renamings"] += 1
        else:
            mode = "split" if r["args"][2] else "atomic"
            summary[mode + "_models"] += 1
            for name, i in [("saved", 0), ("restore", 1), ("write", 2), ("branch", 6)]:
                summary[mode + "_" + name] += sum(v[i] == "1" for v in out["answers"])
    print(
        "checked",
        len(ref),
        "unknown",
        len(failed),
        failed[:3],
        "disagree",
        len(changed),
        changed[:3],
        dict(summary),
        flush=True,
    )
    if pilot:
        require(not failed and not changed, "pilot failed")
    return {"counts": dict(summary), "unknown": failed, "disagree": changed}


def main(d, b, audit, pilot):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    ref = panel()
    require(sha(encode(ref)) == PIN and len(ref) == 24884, "design")
    if pilot:
        representatives = sorted(
            {r["representative"] for r in ref.values() if r["control"]}
        )
        chosen = {representatives[i] for i in (0, 22, 701, 2302, 4001, -1)}
        ref = {k: r for k, r in ref.items() if r["representative"] in chosen}
        require(len(ref) == 24, "pilot size")
    if not audit:
        d.mkdir()

    def stamp():
        return {
            "binary": sha(b.read_bytes()),
            "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
        }

    meta = stamp()
    records = {}
    keys = sorted(ref, key=lambda k: (ref[k]["control"], k))
    with ThreadPoolExecutor(12) as pool:
        for k, r in zip(
            keys, pool.map(lambda k: trial(d, b, k, ref[k], audit), keys), strict=True
        ):
            records[k] = r
            if len(records) % 500 == 0:
                print(len(records), flush=True)
    require(
        stamp() == meta and records.keys() == {z.stem for z in d.glob("*.zip")},
        "tools or inventory",
    )
    out = {"meta": meta, "pin": PIN, "rows": records}
    if not audit:
        dump(d / "results.json", out)
    require(read((d / "results.json").read_bytes()) == out, "archive")
    summary = score(ref, records, pilot)
    if not audit:
        dump(d / "summary.json", summary)
    require(read((d / "summary.json").read_bytes()) == summary, "summary")


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]).resolve(),
        "--audit" in sys.argv,
        "--pilot" in sys.argv,
    )
