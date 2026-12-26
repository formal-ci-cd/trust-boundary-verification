"""Replay on the unchanged full models, including the previously slow fixed-state completion."""

import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path[:0] = [str(D.parent / n) for n in ("v494", "v489")]
from lift489 import receipt
from trial494 import TOOLS, encode, read, require, sha, verify

NAME = "no_pr_artifact_boundary"
PILOT = {"56-chain-K-write", "56-chain-R-write", "64-chain-R-write"}


def cases(g):
    ref = read((D.parent / "v489/rest.json").read_bytes())["full"]
    result = {
        k: r
        for k, r in ref.items()
        if int(k[:2]) >= 56 and (k in PILOT) == (g == "pilot")
    }
    require(len(result) == {"pilot": 3, "rest": 9}[g], g)
    return result


def measure(src, root, b, k, ref):
    folder = src / ("pilot" if k.startswith("56-chain") else "rest") / k
    d = root / k
    d.mkdir()
    for name, label in [("pair.smv", "model"), ("pair.smv.map.json", "mapping")]:
        blob = (folder / name).read_bytes()
        require(sha(blob) == ref[label], k)
        (d / name).write_bytes(blob)
    m = read(blob)
    result = verify(d, b, m, "pin", {NAME: False}, 21600)
    if "unknown" not in result:
        [w] = read((d / "pin.json").read_bytes())["witnesses"]
        result["route"] = receipt(m, w["states"], True, "sample")
    result.update(model=ref["model"], mapping=ref["mapping"])
    (d / "result.json").write_bytes(encode(result))
    return result


def audit(g, doc):
    refs = cases(g)
    require(doc["tools"] == TOOLS and doc["rows"].keys() == refs.keys(), g)
    totals = Counter()
    for k, r in doc["rows"].items():
        require(
            all(r[x] == refs[k][x] for x in ("model", "mapping"))
            and r["elapsed_ms"] > 0
            and r["rss_bytes"] > 0,
            k,
        )
        if "unknown" in r:
            require((r["exit"] or r["timeout"]) and "route" not in r, k)
            totals[r["unknown"]] += 1
            continue
        length, pins, *hashes = r["paths"][NAME]
        obj, start, step, to, role, save, take = r["route"]
        require(
            not r["exit"]
            and not r["timeout"]
            and r["answers"] == {"AG !pr_artifact_boundary": False}
            and len(hashes) == 4
            and all(len(bytes.fromhex(h)) == 32 for h in hashes),
            k,
        )
        require(
            obj == f"object_{step - 4}"
            and start == 0
            and to == int(k[:2])
            and role == "write"
            and 0 < save < take == length == pins,
            k,
        )
        totals.update(complete=1, pinned=pins)
    print(g, totals, flush=True)
    return totals


def main(work, b, src, g):
    resource.setrlimit(resource.RLIMIT_AS, (8 << 30, 8 << 30))

    def tools():
        return [sha(p.read_bytes()) for p in (b, Path(shutil.which("NuSMV")))]

    require(tools() == TOOLS, "executables")
    if g == "rest":
        require(
            audit("pilot", read((work / "pilot/results.json").read_bytes()))["complete"]
            == 3,
            "pilot",
        )
    stage = work / g
    stage.mkdir()
    data = {}
    with ThreadPoolExecutor(9) as pool:
        tasks = {
            pool.submit(measure, src, stage, b, k, r): k for k, r in cases(g).items()
        }
        for result in as_completed(tasks):
            k = tasks[result]
            r = data[k] = result.result()
            print(k, r["elapsed_ms"], r.get("unknown", r.get("route")), flush=True)
    doc = {"tools": tools(), "rows": data}
    (stage / "results.json").write_bytes(encode(doc))
    audit(g, doc)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        for g in ["pilot", "rest"]:
            audit(g, read((D / (g + ".json")).read_bytes()))
    else:
        d, b, src, g = sys.argv[1:]
        main(Path(d), Path(b).resolve(), Path(src), g)
