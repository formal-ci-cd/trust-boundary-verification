"""Unreduced BDD checks over the labelled five-job symmetries. Fail closed at audit."""

import gzip
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v340"))
import trial340 as base
from orders364 import LABELS, covers, expected, inputs, need, panel, template
from trial340 import digest, dump, original, probe, read, run

DIR = Path(__file__).parent
TOOLS = [
    "d34adccb96b87296ff75f1ee89ec768b7f4a5a2a76e20f4829d6af5b059466ff",
    base.STAMP[1],
]
PIN = "d3475db6ed784a565f2f7451832423f0e89159467dfca66859f1d1886745ffed"


def get_panel():
    summary, r = panel()
    need(
        summary == read((DIR / "expected.json").read_bytes()) and summary["pin"] == PIN,
        "panel",
    )
    return set(summary["pilot"]), r


def ir_check(m, c, t):
    jobs = m["ir"]["jobs"]
    owned = {j["id"]: j for j in jobs if j["run"] == 0}
    need(set(owned) == set(LABELS) and len(jobs) == 7, "job set")
    for i, n in enumerate(LABELS):
        job = owned[n]
        need(
            sorted(job["needs"]) == sorted(LABELS[j] for j, k in covers(c) if k == i)
            and job["condition"] == "always()",
            (n, job["needs"], job["condition"]),
        )
        need(
            len(job["steps"]) == 2
            and job["steps"][1]["continue_on_error"] == bool(t & (1 << i)),
            n,
        )
    readers = {j["id"]: j for j in jobs if j["run"] == 1}
    need(
        readers["onsuccess"]["permissions"]["contents"] == "write"
        and readers["onfailure"]["permissions"]["contents"] == "read",
        "privileges",
    )


def one(d, b, k, r, audit):
    if not audit:
        d.mkdir()
    c, t = (int(s, 16) for s in k.split("-"))
    y = inputs(c, t)
    need({n: digest(v) for n, v in y.items()} == r["inputs"], "inputs")
    raw, mapping = original(d / "source", b, y, audit)
    m = read(mapping)
    ir_check(m, c, t)
    model, props = probe(m, raw, r["expected"])
    obs = run(d / "full", model, props, r["expected"], m, 43200, audit)
    if not audit:
        dump(d / "observation.json", obs)
    need(read((d / "observation.json").read_bytes()) == obs, "observation")
    need(
        "unknown" not in obs
        and obs["exit"] == 0
        and not obs["timeout"]
        and len(obs["answers"]) == 33,
        (k, "unknown"),
    )
    answers = "".join(str(obs["answers"][n]) for n in sorted(r["expected"]))
    return [
        answers,
        digest(raw),
        digest(mapping),
        digest(model),
        obs["log"],
        obs["elapsed_ms"],
        obs["rss_bytes"],
    ]


def check(data, reg):
    need(
        data["tools"] == TOOLS
        and data["pin"] == PIN
        and reg.keys() == data["rows"].keys(),
        "identity",
    )
    stats = Counter()
    failures = []
    total = 0
    elapsed = []
    rss = []
    for k, (bits, *rest) in data["rows"].items():
        *hashes, ms, space = rest
        need(
            len(hashes) == 4
            and all(len(bytes.fromhex(h)) == 32 for h in hashes)
            and ms > 0
            and space > 0,
            "measurement",
        )
        need(set(bits) <= set("01") and len(bits) == 33, "answers")
        r = reg[k]
        want = r["expected"]
        need(want == expected(r["type"]) and len(want) == 33, "specs")
        labels = sorted(want)
        got = dict(zip(labels, (b == "1" for b in bits), strict=True))
        for n in labels:
            if got[n] != want[n]:
                failures.append((k, n, got[n]))
        mask = sum(
            v
            for n, v in zip(["only_yes", "only_no", "branch"], [1, 2, 4], strict=True)
            if got["no_boundary_outcome_saved_entry_" + n]
        )
        stats[mask] += 1
        total += r["size"]
        elapsed.append(ms)
        rss.append(space)
    print(
        len(reg),
        "cases",
        len(reg) * 33,
        "queries",
        len(failures),
        "differences",
        failures[:5],
        stats,
        "label weight",
        total,
        "ms",
        median(elapsed),
        max(elapsed),
        "peak bytes",
        max(rss),
        flush=True,
    )
    need(not failures, "mismatch")


def main(root, b, group, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def tools():
        return [digest(v.read_bytes()) for v in (b, Path(shutil.which("NuSMV")))]

    need(tools() == TOOLS and group in ("pilot", "main"), "identity")
    pilot, reg = get_panel()
    if group == "main":
        prev = read((root / "pilot/results.json").read_bytes())
        check(prev, {k: reg[k] for k in pilot})
    selected = {k: r for k, r in reg.items() if (k in pilot) == (group == "pilot")}
    path = root / group
    if not audit:
        path.mkdir()

    def task(k):
        return one(path / k, b, k, selected[k], audit)

    data = {"tools": TOOLS, "pin": PIN, "rows": {}}
    with ThreadPoolExecutor(5) as pool:
        for k, row in zip(selected, pool.map(task, selected), strict=True):
            data["rows"][k] = row
            if len(data["rows"]) % 500 == 0:
                print(group, len(data["rows"]), flush=True)
    need(tools() == TOOLS, "tool change")
    if not audit:
        dump(path / "results.json", data)
    need(read((path / "results.json").read_bytes()) == data, "group output")
    check(data, selected)
    if group == "main":
        data["rows"].update(prev["rows"])
        check(data, reg)
        filename = root / "results.json.gz"
        if not audit:
            filename.write_bytes(gzip.compress(template.encode(data), mtime=0))
        need(read(gzip.decompress(filename.read_bytes())) == data, "packet")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        _, reg = get_panel()
        check(read(gzip.decompress((DIR / "results.json.gz").read_bytes())), reg)
    else:
        main(
            Path(sys.argv[1]).resolve(),
            Path(sys.argv[2]).resolve(),
            sys.argv[3],
            "--audit" in sys.argv,
        )
