"""Count the ten remaining diagrams that were outside the first replay."""

import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v357"))
from run357 import P, dump, need, read, sha, trial


def remaining():
    raw = (V / "v341/forecast.json").read_bytes()
    need(sha(raw) == P, "reference")
    obj = read(raw)
    measured = read((V / "v357/summary.json").read_bytes())
    done = {k for t in measured.values() for k in t["rows"]} - {"toy"}
    todo = {k: v for k, v in obj["rows"].items() if k not in done}
    need(
        len(done) == 36
        and len(todo) == 10
        and all(r["pool"] == "large" for r in todo.values()),
        "residuals",
    )
    return obj["solver"], todo


def verify(data):
    solver, ref = remaining()
    need(data["solver"] == solver and data["rows"].keys() == ref.keys(), "population")
    for k, v in data["rows"].items():
        r = ref[k]
        need(
            v["initial"] == "180"
            and v["reachable"] == r["states"]
            and v["diameter"] == int(r["diameter"]),
            k,
        )
    print("checked", len(ref))


def main(d, models, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    solver, ref = remaining()
    b = Path(shutil.which("NuSMV"))
    need(sha(b.read_bytes()) == solver, "solver")
    if not audit:
        d.mkdir()
    output = {}
    with ThreadPoolExecutor(4) as pool:
        work = {
            pool.submit(trial, d / k, models / k, r, audit): k
            for k, r in sorted(ref.items(), reverse=True)
        }
        for t in as_completed(work):
            k = work[t]
            r = t.result()
            p = d / k / "entry.json"
            if not audit:
                dump(p, r)
            need(read(p.read_bytes()) == r, k)
            output[k] = r
            print(k, r["display"], r["reachable"], r["nodes"], flush=True)
    need(sha(b.read_bytes()) == solver, "solver")
    data = {"solver": solver, "rows": output}
    p = d / "results.json"
    if not audit:
        dump(p, data)
    need(read(p.read_bytes()) == data, "records")
    verify(data)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        verify(read(Path(__file__).with_name("results.json").read_bytes()))
    else:
        main(
            Path(sys.argv[1]).resolve(),
            Path(sys.argv[2]).resolve(),
            "--audit" in sys.argv,
        )
