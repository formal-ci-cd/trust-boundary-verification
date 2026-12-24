"""Check pairing within one execution in addition to the five policy stages."""

import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v301"))
from check301 import SYMBOLS, dump, measure, need, read
from controls import cases, encode, panel, sha

PIN = "21a3e490b37a0267a2ca545a16ce0689b3e5247e5564ef0aacf800a6a5700395"


def probe(k, m, raw):
    route, bits = k.split("-")
    objects = {o["id"]: o for o in m["objects"]}
    jobs = m["ir"]["jobs"]
    receipts = {}
    for r in m["object_receipts"]:
        obj = objects[r["object"]]
        src, dst = jobs[obj["job"]], jobs[r["job"]]
        j = ["read0", "read1"].index(dst["id"])
        i = ["a", "b"].index(src["id"])
        need(
            (src["run"], obj["step"], dst["run"], r["step"]) == (0, 1, 1, 0)
            and str(i) == route[j]
            and obj["name"] == "item" + str(i)
            and not obj["cache"]
            and j not in receipts,
            k,
        )
        receipts[j] = m["run_pair"]["object_restorations"][r["received"]]
    need(len(receipts) == len(set(receipts.values())) == 2, k)
    first, second = receipts[0], receipts[1]
    low = (
        " | ".join(
            h
            for j, h in receipts.items()
            if bits[int(route[j])] == "0" or bits[4] == "0"
        )
        or "FALSE"
    )
    high = " | ".join(h for j, h in receipts.items() if bits[j + 2] == "1") or "FALSE"
    core, sep, tail = raw.partition(b"CTLSPEC NAME ")
    need(
        sep
        and all(line.startswith(sep) for line in (sep + tail).splitlines())
        and b"trial304_" not in core,
        k,
    )
    aliases = f"""
DEFINE
  trial304_both := {first} & {second};
  trial304_unpaired := ({low}) & ({high});
"""
    props = {s: m["properties"]["no_" + s] for s in SYMBOLS}
    props.update(
        first="AG !" + first,
        second="AG !" + second,
        both="AG !trial304_both",
        unpaired="AG !trial304_unpaired",
    )
    queries = "CTLSPEC FALSE;\n" + "".join(f"CTLSPEC {p};\n" for p in props.values())
    return core + (aliases + queries).encode(), props


def review(data):
    ref = cases()
    rows = data["rows"]
    need(
        data["pin"] == sha(encode(ref)) == PIN
        and sorted(v[0] for v in rows) == sorted(ref),
        "registry",
    )
    for k, bits, *_ in rows:
        need(bits == "".join(str(int(x)) for x in ref[k]["expected"]), [k, bits])
    print(
        len(rows),
        [col.count("1") for col in zip(*(v[1] for v in rows), strict=True)],
        [k for k, v, *_ in rows if v[4] == "0" and v[-1] == "1"],
    )


def trial(d, b, audit):
    ref = cases()
    need(sha(encode(ref)) == PIN, "pin")
    if not audit:
        d.mkdir()
    tools = [b, Path(shutil.which("NuSMV"))]
    stamp = [sha(t.read_bytes()) for t in tools]
    with ThreadPoolExecutor(8) as workers:
        futures = [
            workers.submit(measure, k, ref[k], d, b, audit, f, partial(probe, k))
            for k, f, _ in panel()
        ]
        rows = [j.result() for j in futures]
    need(stamp == [sha(t.read_bytes()) for t in tools], "tools")
    data = {"pin": PIN, "executables": stamp, "rows": rows}
    p = d / "results.json"
    if not audit:
        dump(p, data)
    need(read(p.read_bytes()) == data, "replay")
    review(data)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        review(read(Path(__file__).with_name("results.json").read_bytes()))
    else:
        resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
        trial(
            Path(sys.argv[1]).resolve(),
            Path(sys.argv[2]).resolve(),
            "--audit" in sys.argv,
        )
