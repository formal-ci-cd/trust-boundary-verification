"""Integrate archived probes on a single release; no change to older reference records."""

import json
import resource
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path

V = Path(__file__).resolve().parents[1]
STAMP = [
    "490a1491b484718862da4b82ee1d3188f654c393591c9418fcc573a0376a0997",
    "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f",
]
SETS = {
    "origin": ("v311/observed", None, 84),
    "shell": ("v325/after", None, 174),
    **{
        k: ("v313/" + k, "v313/test313", n)
        for k, n in [("dev", 36), ("test", 480), ("sensitivity", 24)]
    },
    "deletion": ("v315/results", "v315/compare315", 96),
    "completion": ("v322/results", "v322/both322", 2880),
}


def need(ok, why):
    if not ok:
        raise ValueError(why)


def sha(raw):
    return sha256(raw).hexdigest()


def read(p):
    def unique(x):
        v = dict(x)
        need(len(v) == len(x), "duplicate field")
        return v

    return json.loads(p.read_bytes(), object_pairs_hook=unique)


def dump(p, v):
    with p.open("x") as f:
        json.dump(v, f, sort_keys=True, indent=2)
        f.write("\n")


def prior(key):
    return V / (SETS[key][0] + ".json")


def strict(d, b, key, audit, stamp):
    sys.path[:0] = [str(V / "v311"), str(V / "v325")]
    if not audit:
        d.mkdir()
    if key == "origin":
        from solve311 import digest, encode, one, panel, workflows

        info = encode(panel())
        need((V / "v311/registry.json").read_bytes() == info, "inputs")
        with ThreadPoolExecutor(5) as pool:
            tasks = {k: pool.submit(one, d, b, k, f, audit) for k, f, _ in workflows()}
            raw = {
                "tools": stamp,
                "registry": digest(info),
                "rows": {k: j.result() for k, j in tasks.items()},
            }
    else:
        from check325 import PIN, analyze, data, one, panel, registry

        need(sha(data(registry())) == PIN, "inputs")
        with ThreadPoolExecutor(5) as pool:
            tasks = {k: pool.submit(one, d, b, k, f, t, audit) for k, f, t in panel()}
            raw = {
                "tools": stamp,
                "pin": PIN,
                "rows": {k: j.result() for k, j in tasks.items()},
            }
        raw["results"] = analyze(raw)
    if not audit:
        dump(d / "results.json", raw)
    need(raw == read(d / "results.json"), key)


def compare(d, key, stamp=STAMP):
    base = read(prior(key))
    previous = base["tools"]
    need(previous[1] == stamp[1], "solver")
    new = read(d / key / "results.json")
    need(new == {**base, "tools": stamp}, key + " record mismatch")
    if key == "completion":
        n = len(new["rows"]) * 3
    elif key == "deletion":
        n = sum(len(t) for t in new["rows"].values())
    else:
        n = len(new["rows"])
    need(n == SETS[key][2], "inventory")
    return {
        "original": sha(prior(key).read_bytes()),
        "solver": stamp[1],
        "binary": stamp[0],
        "replay": sha((d / key / "results.json").read_bytes()),
        "n": n,
    }


def verify(d, b, key, stamp=STAMP):
    def identifiers():
        return [sha(p.read_bytes()) for p in (b, Path(shutil.which("NuSMV")))]

    need(identifiers() == stamp, "binary or solver")
    for audit in (False, True):
        if key in ("origin", "shell"):
            strict(d / key, b, key, audit, stamp)
        else:
            cmd = [sys.executable, "-B", V / (SETS[key][1] + ".py"), d / key, b]
            if key in ("dev", "test", "sensitivity"):
                cmd.append(key)
            if audit:
                cmd.append("--audit")
            subprocess.run(cmd, check=True)
        need(identifiers() == stamp, "executable")
        print(key, audit, compare(d, key, stamp), flush=True)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    dest = Path(__file__).with_name("replay.json")
    if len(sys.argv) == 1:
        data = read(dest)
        need(data.keys() == SETS.keys(), "records")
        for k, r in data.items():
            raw = {**read(prior(k)), "tools": STAMP}
            need(
                r
                == {
                    "original": sha(prior(k).read_bytes()),
                    "replay": sha(
                        (json.dumps(raw, sort_keys=True, indent=2) + "\n").encode()
                    ),
                    "binary": STAMP[0],
                    "solver": STAMP[1],
                    "n": SETS[k][2],
                },
                k,
            )
        print("matched", list(data))
    elif sys.argv[1] == "--group":
        verify(Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve(), sys.argv[4])
    else:
        d, b = (Path(x).resolve() for x in sys.argv[1:3])
        if "--audit" not in sys.argv:
            d.mkdir()
            for k in SETS:
                subprocess.run(
                    [sys.executable, "-B", __file__, "--group", d, b, k], check=True
                )
            dump(d / "replay.json", {k: compare(d, k) for k in SETS})
        need(read(d / "replay.json") == {k: compare(d, k) for k in SETS}, "integrated")
