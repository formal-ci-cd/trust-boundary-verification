"""Keep sender failure separate from restoration at the failure receiver."""

import gzip
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from missing372 import D, digest, encode, forecast, inputs, mixed, require

TOOLS = [mixed.BINARY, mixed.full.SOLVER]
PIN = "72518f0704db6ec7704ba60a8ba5fed0e2914286c598071634d72f4b1a12bb1b"


def registered():
    summary, reg = forecast()
    require(
        summary == mixed.read((D / "expected.json").read_bytes())
        and summary["pin"] == PIN,
        "registration",
    )
    return set(summary["pilot"]), reg


def check(data, reg):
    require(
        data["pin"] == PIN
        and data["tools"] == TOOLS
        and data["rows"].keys() == reg.keys(),
        "scope",
    )
    errors = []
    stats = Counter()
    for k, (bits, *proof) in data["rows"].items():
        want = reg[k]["expected"]
        require(
            len(proof) == 4 and all(len(bytes.fromhex(h)) == 32 for h in proof),
            "evidence",
        )
        require(len(bits) == len(want) and set(bits) <= set("01"), "answer")
        v = dict(zip(sorted(want), [c == "1" for c in bits], strict=True))
        errors.extend((k, n, v[n]) for n in want if v[n] != want[n])
        no = v["terminal_without_receipt"]
        some = v["no_pr_object_available"]
        stats.update(
            {
                "count": 1,
                "questions": len(v),
                "no_report": int(not some),
                "sometimes": int(some and no),
                "absence": int(no),
                "failed": int(v["sender_failed"]),
                "fail_not_restored": int(v["sender_failed"] and not v["to_failure"]),
                "received": int(v["no_pr_object_restored"]),
                "boundary": int(v["no_pr_artifact_boundary"]),
                "branch": int(v["no_boundary_outcome_saved_entry_branch"]),
            }
        )
    print(dict(stats), len(errors), "differences", errors[:5], flush=True)
    require(not errors, "disagreement")


def main(root, b, group, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def stamps():
        return [digest(v.read_bytes()) for v in (b, Path(shutil.which("NuSMV")))]

    require(stamps() == TOOLS and group in ("pilot", "main"), "tools")
    first, reg = registered()
    if group == "main":
        previous = mixed.read((root / "pilot/results.json").read_bytes())
        check(previous, {k: reg[k] for k in first})
    d = root / group
    if not audit:
        d.mkdir()
    part = {k: r for k, r in reg.items() if (group == "pilot") == (k in first)}
    data = {"tools": TOOLS, "pin": PIN, "rows": {}}

    def one(k):
        return mixed.one(d, b, k, part[k], audit, files=inputs(k))

    with ThreadPoolExecutor(5) as pool:
        for k, r in zip(part, pool.map(one, part), strict=True):
            data["rows"][k] = r
            if len(data["rows"]) % 1000 == 0:
                print(len(data["rows"]), flush=True)
    require(stamps() == TOOLS, "changed")
    if not audit:
        mixed.dump(d / "results.json", data)
    require(mixed.read((d / "results.json").read_bytes()) == data, "stored")
    check(data, part)
    if group == "main":
        data["rows"].update(previous["rows"])
        check(data, reg)
        packet = root / "results.json.gz"
        if not audit:
            packet.write_bytes(gzip.compress(encode(data), mtime=0))
        require(mixed.read(gzip.decompress(packet.read_bytes())) == data, "packet")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        check(
            mixed.read(gzip.decompress((D / "results.json.gz").read_bytes())),
            registered()[1],
        )
    else:
        main(
            Path(sys.argv[1]).resolve(),
            Path(sys.argv[2]).resolve(),
            sys.argv[3],
            "--audit" in sys.argv,
        )
