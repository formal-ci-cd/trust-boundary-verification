"""Recover both CTL serializations per overlapping key. No stored answers required on compiler host."""

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / v) for v in ("v388", "v397")]
from compare397 import pairs
from replay388 import FLAG, keys, need, questions, read, sha, template, variants
from run375 import original

BIN = "514032ee722d6b6f761d6ef15a9b40d3dfdf2a927c4a7a7f48fd18900eef7611"


def membership(stage):
    labels, old = keys(stage)
    grouped = read((D / "labels.json").read_bytes())
    need(sorted(grouped) == labels and len(set(labels)) == 48, "labels")
    added = {k for p in pairs() for k in p}
    need(len(added) == 10350, "new keys")
    if stage == "pilot":
        added = {
            k for p in read((V / "v398/plan.json").read_bytes())["pilot"] for k in p
        }
    jobs = [(k, False, k in added) for k in old]
    jobs += [(k, True, False) for k in old]
    jobs += [(k, False, True) for k in sorted(added.difference(old))]
    # The orderings available for a row depend on the full historical tables.
    # Some pilot entries from v398 appear in v375 only outside its own pilot.
    return labels, grouped, jobs, set(old if stage == "full" else keys("full")[1])


def permutation(a, b):
    left = a.split(b"CTLSPEC ")
    right = b.split(b"CTLSPEC ")
    need(
        left[:2] == right[:2]
        and left[1] == b"FALSE;\n"
        and len(left) == 50
        and sorted(left[2:]) == sorted(right[2:]),
        "not a permutation",
    )


def execute(binary, dest, stage):
    labels, grouped, jobs, old = membership(stage)

    def one(args):
        k, flag, extra = args
        with TemporaryDirectory(dir=dest) as tmp:
            raw, meta = original(
                Path(tmp) / "src", binary, variants(k)[int(flag)], False
            )
            m = read(meta)
            need(m.get(FLAG, False) is flag, "mode")
            a, p = questions(k, m, raw, dict.fromkeys(labels))
            need(a.count(b"CTLSPEC ") == 49, "size")
            extra_sha = None
            if extra:
                b, q = questions(k, m, raw, dict.fromkeys(grouped))
                need(p == q and a != b, "names and expressions")
                permutation(a, b)
                extra_sha = sha(b)
            return [
                k,
                flag,
                sha(raw),
                sha(meta),
                sha(a) if k in old else None,
                extra_sha,
            ]

    need(sha(binary.read_bytes()) == BIN, "binary")
    dest.mkdir()
    t = time.monotonic()
    stamp = sha256()
    with (dest / "hashes.jsonl").open("xb") as f, ThreadPoolExecutor(4) as pool:
        for i in range(0, len(jobs), 512):
            for row in pool.map(one, jobs[i : i + 512]):
                data = template.encode(row)
                f.write(data)
                stamp.update(data)
            if i % 16384 == 0:
                print(
                    i + len(jobs[i : i + 512]),
                    round(time.monotonic() - t, 2),
                    flush=True,
                )
    need(sha(binary.read_bytes()) == BIN, "binary")
    report = {
        "bin": BIN,
        "seconds": round(time.monotonic() - t, 4),
        "stage": stage,
        "jobs": len(jobs),
        "rows_sha": stamp.hexdigest(),
    }
    print(report, flush=True)
    (dest / "run.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    execute(Path(sys.argv[1]).resolve(), Path(sys.argv[2]), sys.argv[3])
