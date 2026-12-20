"""Only extend the six observed timeout windows. Retain the original results."""

from stretch import read, digest, emit, safety, require, SYMBOLS, check_solver
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from collections import Counter
import sys, resource


def run(b, d, audit):
    check_solver()
    resource.setrlimit(resource.RLIMIT_AS, (5 << 30, 5 << 30))
    require(
        digest(b) == "7fab76c98c0ad96a4b7bd6cc794c2f7cbf25623373cd473cd46c3538ac6d5e5c",
        "compiler",
    )
    require(
        digest(d / "models/rows.json")
        == "18c02b8cd3f6aad7c462cf75c671fd3ce78b603fefafbd694608513c24a88210"
        and digest(d / "bdd/rows.json")
        == "fa36168998963beafc609140c80e5ce3952bf9ddfdca30586ab00227dda38a5b",
        "prior",
    )
    prev = read(d / "bdd/rows.json")
    base = read(d / "models/rows.json")
    keys = [
        k
        for k, v in prev.items()
        if v["reason"] == "timeout" and v["answer"] == "unknown"
    ]
    require(len(keys) == 6, "cohort")
    out = d / "extended"
    if not audit:
        out.mkdir()

    def trial(k):
        p = d / "models" / k / "pair.smv"
        require(
            digest(p) == base[k]["model"]
            and digest(p.with_suffix(".smv.map.json")) == base[k]["mapping"],
            "archive",
        )
        ans = safety(b, p, out / k, "bdd", SYMBOLS["contents-write"], 10800, audit)
        original = read(d / "bdd" / k / "record.json")["args"]
        require(
            [x if x != "1200" else "10800" for x in original]
            == read(out / k / "record.json")["args"],
            "same invocation",
        )
        print(k, ans["answer"], ans["ms"], flush=True)
        return ans

    with ThreadPoolExecutor(6) as pool:
        rows = dict(zip(keys, pool.map(trial, keys), strict=True))
    emit(out / "rows.json", rows)
    print(Counter(x["answer"] for x in rows.values()))


if __name__ == "__main__":
    run(Path(sys.argv[1]).resolve(), Path(sys.argv[2]), sys.argv[3:] == ["--audit"])
