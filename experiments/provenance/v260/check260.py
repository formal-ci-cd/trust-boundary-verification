"""Differential checks on identical producer DAGs with only the overwrite model varied."""

import resource
import shutil
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from design260 import cases, design, encode, require, sha, summary
from recount247 import bits
from routes247 import dump, one, read

PIN = "e2c32e497da675b2c4bb3925b6e33903037b459a25d50f26e66c2317c05fe9a9"
MODES = ["atomic", "split"]


def check(d, b, item, audit):
    k, _, y, a, z = item
    outcomes = {}
    for i, expected in enumerate((a, z)):
        src = {
            **y,
            "settings.json": encode(
                {**read(y["settings.json"]), "split_artifact_overwrite": bool(i)}
            ),
        }
        dest = d / MODES[i]
        obs = one(dest, b, (k, src, expected), audit)
        with zipfile.ZipFile(dest / (k + ".zip")) as f:
            m = read(f.read("pair.smv.map.json"))
            require(
                m.get("split_artifact_overwrite", False) is bool(i) and not f.testzip(),
                k,
            )
            pending = {s for s in m["variables"] if s.startswith("artifact_pending_j")}
            require(
                pending
                == {
                    f"artifact_pending_j{j}_s1"
                    for j, mode in enumerate(k.split("-")[1])
                    if i and int(mode) >= 3
                },
                (k, pending),
            )
        group = {v: obs[v] for v in ("model", "log", "probe")}
        if "unknown" in obs:
            group.update(unknown=obs["unknown"])
        else:
            group.update(
                answers=[bits(row) for row in obs["answers"]],
                aggregate=bits(obs["aggregate"]),
            )
        outcomes[MODES[i]] = group
    return outcomes


def compare(raw, ref):
    require(raw["pin"] == PIN and ref.keys() == raw["rows"].keys(), "registry")
    different = []
    unknown = []
    table = {}
    for k, r in raw["rows"].items():
        require(set(r) == set(MODES), "modes")
        collected = []
        for tag, expected in zip(MODES, ref[k]["answers"], strict=True):
            obs = r[tag]
            if "unknown" in obs:
                unknown.append((k, tag))
                continue
            observed = obs["answers"]
            require(
                len(observed) == len(expected)
                and all(len(s) == 13 and set(s) <= {"0", "1"} for s in observed),
                "shape",
            )
            if observed != [bits(v) for v in expected]:
                different.append((k, tag))
            for i in range(3):
                require(
                    (obs["aggregate"][i] == "1") == any(v[i] == "1" for v in observed),
                    "aggregate",
                )
            collected.append([[v == "1" for v in s] for s in observed])
        if len(collected) == 2:
            table[k] = {"orders": ref[k]["orders"], "answers": collected}
    print(
        "paired",
        len(table),
        "unknown",
        len(unknown),
        unknown[:3],
        "different",
        len(different),
        different[:3],
    )
    print(summary(table))
    return not unknown and not different


def main(d, b, audit, pilot):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    ref = design()
    require(sha(encode(ref)) == PIN, "precommitment")
    if pilot:
        ref = {
            k: v
            for i, (k, v) in enumerate(ref.items())
            if i % 135 == 0
            or k in ["00-141", "00-444", "00-114", "01-114", "03-443", "00-344"]
        }
    if not audit:
        d.mkdir()
        for tag in MODES:
            (d / tag).mkdir()

    def stamp():
        return {
            "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
            "binary": sha(b.read_bytes()),
        }

    meta = stamp()
    tasks = [item for item in cases() if item[0] in ref]
    rows = {}
    with ThreadPoolExecutor(12) as pool:
        for item, value in zip(
            tasks, pool.map(lambda x: check(d, b, x, audit), tasks), strict=True
        ):
            rows[item[0]] = value
            if len(rows) % 100 == 0:
                print(len(rows), flush=True)
    require(
        meta == stamp()
        and all(
            {z.stem for z in (d / tag).glob("*.zip")} == ref.keys() for tag in MODES
        ),
        "inventory",
    )
    result = {"meta": meta, "pin": PIN, "rows": rows}
    if not audit:
        dump(d / "results.json", result)
    require(read((d / "results.json").read_bytes()) == result, "audit")
    ok = compare(result, ref)
    if pilot:
        require(ok, "pilot")


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]).resolve(),
        "--audit" in sys.argv,
        "--pilot" in sys.argv,
    )
