"""Read published records without solver dependencies or loss of the timeout category."""

import json
from hashlib import sha256
from pathlib import Path

V = Path(__file__).resolve().parents[1]


def read(name):
    return json.loads((V / name).read_bytes())


def check(ok, label):
    if not ok:
        raise ValueError(label)


def verify():
    a = read("v38/results.json")
    b = read("v39/results.json")
    c = read("v31/results.json")
    check(a["solver"] == b["solver"] == c["solver"], "solver")
    check(
        sha256((V / "v38/results.json").read_bytes()).hexdigest()
        == b["source_summary"],
        "inputs",
    )
    keys = set(read("v34/model-pins.json"))
    check(len(keys) == 24, "keys")
    required = {
        f"{p}/{k}/{g}/{s}"
        for p in ("first", "second")
        for k in keys
        for g in ("fixed", "free")
        for s in ("sat", "backward")
    }

    def matched(key, item, base):
        check(item["model"] == base, "query")
        if item["exit"]:
            check(
                item["status"] == "timeout"
                and item["exit"] == -9
                and item["elapsed_ms"] >= 59990
                and item["answers"]
                == dict.fromkeys(("initial", "single", "both"), "unknown"),
                "time budget",
            )
            return False
        want = {
            "initial": "reach",
            "both": "reach",
            "single": "reach" if key.startswith("per-") else "unreachable",
        }
        check(
            item["answers"] == want and item["status"] == "match", "unexpected answer"
        )
        return True

    lost = {}
    totals = {}
    for k in keys:
        for phase in ("first", "second"):
            for group in ("fixed", "free"):
                sat = a["records"][f"{phase}/{k}/{group}/sat"]
                query = a["records"][f"first/{k}/{group}/sat"]["model"]
                check(matched(k, sat, query), "SAT unfinished")
                row = a["records"][f"{phase}/{k}/{group}/backward"]
                if not matched(k, row, query):
                    lost.setdefault((phase, group), set()).add(k)
    check(
        lost["first", "fixed"] == lost["second", "fixed"]
        and len(lost["first", "fixed"]) == 3,
        "fixed",
    )
    check(
        lost["first", "free"] == lost["second", "free"]
        and len(lost["first", "free"]) == 6,
        "free",
    )
    required |= {f"retry/{k}/free/backward" for k in lost["first", "free"]}
    check(set(a["records"]) == required, "original denominators")
    comparison = set()
    for mode in ["backward", "forward", "forward-backward"]:
        complete = set()
        final = set()
        for k in keys:
            h = a["records"][f"first/{k}/free/sat"]["model"]
            if mode == "backward":
                first = a["records"][f"first/{k}/free/backward"]
                long = a["records"].get(f"retry/{k}/free/backward")
            else:
                comparison.add(f"initial/{k}/{mode}")
                first = b["records"][f"initial/{k}/{mode}"]
                long = b["records"].get(f"long/{k}/{mode}")
            if matched(k, first, h):
                complete.add(k)
                final.add(k)
                check(long is None, "extra trial")
            else:
                if mode != "backward":
                    comparison.add(f"long/{k}/{mode}")
                check(k in lost["first", "free"] and long is not None, "missing retry")
                if matched(k, long, h):
                    final.add(k)
                else:
                    check(long["elapsed_ms"] >= 719990, "short retry")
        check(keys - final == {"per-edge-8", "per-edge-16", "per-edge-32"}, "remaining")
        totals[mode] = [len(complete), len(final - complete), len(final)]
    check(set(b["records"]) == comparison and len(comparison) == 59, "directions")
    check(
        totals
        == {
            "backward": [18, 3, 21],
            "forward": [19, 2, 21],
            "forward-backward": [18, 3, 21],
        },
        "table",
    )
    check(len(c["records"]) == 5, "original sample")
    for k, r in c["records"].items():
        sat = a["records"][f"first/{k}/fixed/sat"]
        check(
            sat["answers"] == r["sat"]["answers"] and not r["sat"]["exit"], "fixed SAT"
        )
        check(sat["model"] == read("v31/models.json")[k]["query"], "fixed input")
        for name in ["backward", "extended"]:
            data = r[name]
            if k.startswith("per-edge-"):
                check(
                    data["timeout"]
                    and data["exit"] == -9
                    and data["elapsed_ms"] >= (6239990 if name == "extended" else 59990)
                    and set(data["answers"].values()) == {"unknown"},
                    "fixed timeout",
                )
            else:
                check(
                    data["answers"] == sat["answers"]
                    and not data["exit"]
                    and not data["timeout"],
                    "fixed result",
                )
    long = read("v38/paired.json")
    check(long["solver"] == a["solver"] and long["limit_seconds"] == 6240, "settings")
    pending = {
        k
        for k in keys
        if a["records"].get(f"retry/{k}/free/backward", {}).get("status") == "timeout"
    }
    check(set(long["records"]) == pending and len(pending) == 3, "104-minute subset")
    for k, item in long["records"].items():
        previous = a["records"][f"retry/{k}/free/backward"]
        check(
            item["model"] == previous["model"]
            and item["commands"] == read("v34/model-pins.json")[k]["backward/commands"],
            "query drift",
        )
        check(
            item["timeout"]
            and item["exit"] == -9
            and item["elapsed_ms"] >= 6239990
            and item["stage"] == "both"
            and item["answers"]
            == dict.fromkeys(("initial", "both", "single"), "unknown"),
            "long-budget timeout",
        )
        print(k, "104 min timeout, peak MiB", round(item["rss_bytes"] / 2**20, 1))
    print("initial, added, final", totals)


if __name__ == "__main__":
    verify()
