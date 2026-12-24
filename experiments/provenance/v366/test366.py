"""Exercise mixed waits with the normal Rust compiler and an unreduced CTL transition relation."""

import gzip
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path[:0] = [str(D.parent / q) for q in ("v367", "v346")]
import parallel346 as full
import reference347 as group
import reference367 as reference
from reference347 import digest, encode
from trial338 import dump, original, read, require, run

PIN = "18b0732bb93e8a167054d6983cafb6b8a56125441d90096bc93eaf2f207de037"
BINARY = "b1d9a25214054869274157f1d74c88dd7b7cda70c9ef266b852ad709b2a72281"
PROBES = ("RHH-101-01-BBF", "RHH-101-01-BFF", "RRH-001-01-BFB")
LABELS = (
    "no_pr_artifact_boundary",
    "no_boundary_outcome_saved_entry_branch",
    "sender_failed",
)


def panel():
    r = reference.registry()
    require(
        len(r) == 2656
        and sum(len(v["expected"]) for v in r.values()) == 112672
        and digest(encode(r)) == PIN,
        "pin",
    )
    first = {}
    for k in sorted(r):
        first.setdefault(k.rsplit("-", 1)[1], k)
    return set(PROBES) | set(first.values()), r


def queries(k, raw, m, labels, *, control=None):
    layout, soft, rights, order = k.split("-")
    jobs = m["ir"]["jobs"]
    require(
        len(jobs) == 3
        and jobs[0]["id"] == "publish"
        and m["disable_cancel_input"]
        and m["require_artifact_selection"]
        and m["primary_property"] == "no_pr_artifact_boundary",
        "scope",
    )
    require(
        [d["code"] for d in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        "diagnostics",
    )
    extras = {
        "sender_failed": "pc_j0 = failed",
        "terminal_without_receipt": "boundary_outcome_end & !pr_object_restored",
    }
    size = len(layout)
    mask = sum(1 << i for i, v in enumerate(order) if v == "F")
    require(control in (None, "sequential", "parallel"), "unknown form")
    require(len(jobs[0]["steps"]) == size + 1 and len(m["objects"]) == size, "size")
    if control == "sequential":
        require(
            set(order) == {"F"} and "parallel_choice_j0_s1" not in m["variables"],
            "no races",
        )
        grouping = None
    else:
        require(m["variables"]["parallel_choice_j0_s1"]["kind"] == "IVAR", "selection")
        grouping = {"first": 1, "count": size}
        if control is None:
            grouping.update(
                join={"kind": "wait-all", "step": size + 1}, foreground_mask=mask
            )
        else:
            require(set(order) == {"B"}, "parallel control")
    for i, s in enumerate(jobs[0]["steps"][1:]):
        origin = (
            f".steps[1].parallel[{i}]" if control == "parallel" else f".steps[{i + 1}]"
        )
        require(
            s["source"].endswith(origin)
            and s["continue_on_error"] == (soft[i] == "1")
            and s.get("parallel") == grouping,
            "positions",
        )
        extras[f"child{i}_skipped"] = f"outcome_j0_s{i + 1} = v736b6970706564"
    owns = {o["id"]: o["step"] - 1 for o in m["objects"] if o["job"] == 0}
    require(
        set(owns.values()) == set(range(size))
        and all(
            o["name"] == ("report" if layout[owns[o["id"]]] == "R" else "helper")
            for o in m["objects"]
        ),
        "owners",
    )
    require(len(m["object_receipts"]) == layout.count("R") * 2, "scope of report")
    for kind, w in zip(("success", "failure"), rights, strict=True):
        [job] = [
            j for j, q in enumerate(jobs) if q["id"] == "on" + kind and q["run"] == 1
        ]
        require(
            jobs[job]["permissions"]["contents"] == ("write" if w == "1" else "read"),
            "right",
        )
        markers = {}
        for t in m["object_receipts"]:
            if t["job"] != job:
                continue
            i = owns[t["object"]]
            latch = t["received"] + "_pr_restored"
            require(
                layout[i] == "R"
                and i not in markers
                and t["step"] == 0
                and latch in m["variables"],
                "generation",
            )
            markers[i] = extras[f"child{i}_{kind}"] = latch
        require(len(markers) == layout.count("R"), "readers")
        extras["to_" + kind] = "(" + " | ".join(markers.values()) + ")"
    extras["joint"] = extras["to_success"] + " & " + extras["to_failure"]
    props = {n: m["properties"][n] for n in labels if n not in extras}
    text = raw.decode()
    prefix, sep, end = text.partition("CTLSPEC NAME ")
    require(
        sep
        and all(z.startswith(sep) for z in (sep + end).splitlines())
        and len(props) == 29
        and all(
            text.count(f"CTLSPEC NAME {n} := {e};\n") == 1 for n, e in props.items()
        )
        and "obs366_" not in text,
        "queries",
    )
    core = prefix + "DEFINE\n"
    for n, e in extras.items():
        core += f"  obs366_{n} := {e};\n"
        props[n] = "AG !obs366_" + n
    require(props.keys() == labels.keys(), "inventory")
    return (
        core + "CTLSPEC FALSE;\n" + "".join(f"CTLSPEC {e};\n" for e in props.values())
    ).encode(), props


def one(root, b, k, row, audit, *, control=None, files=None):
    d = root / k
    if not audit:
        d.mkdir()
    require(control is None or files is not None, "controlled input")
    y = reference.inputs(k) if files is None else files
    require({n: digest(v) for n, v in y.items()} == row["inputs"], "inputs")
    raw, mapping = original(d / "source", b, y, audit)
    m = read(mapping)
    model, props = queries(k, raw, m, row["expected"], control=control)
    obs = run(d / "full", model, props, row["expected"], m, 43200, audit)
    if not audit:
        dump(d / "observation.json", obs)
    require(read((d / "observation.json").read_bytes()) == obs, "storage")
    require(
        "unknown" not in obs and not obs["timeout"] and obs["exit"] == 0, (k, "unknown")
    )
    return [
        "".join(str(obs["answers"][n]) for n in sorted(row["expected"])),
        digest(raw),
        digest(mapping),
        digest(model),
        obs["log"],
    ]


def check(data, reg):
    require(
        data["rows"].keys() == reg.keys()
        and data["tools"] == [BINARY, full.SOLVER]
        and data["pin"] == PIN,
        "packet",
    )
    totals = Counter()
    diff = Counter()
    issues = []
    for k, (bits, *proof) in data["rows"].items():
        target = reg[k]["expected"]
        require(
            len(proof) == 4
            and all(len(bytes.fromhex(h)) == 32 for h in proof)
            and set(bits) <= set("01")
            and len(bits) == len(target),
            "row",
        )
        answer = dict(zip(sorted(target), [x == "1" for x in bits], strict=True))
        issues.extend((k, n) for n, v in answer.items() if v != target[n])
        totals.update(
            {
                "cases": 1,
                "queries": len(target),
                "any_skip": int(
                    any(v for n, v in answer.items() if n.endswith("_skipped"))
                ),
            }
        )
        prior, order = k.rsplit("-", 1)
        for n in LABELS:
            totals[n] += int(answer[n])
        for mode, ref in (
            ("parallel", group.expected(prior)),
            ("sequential", reference.expected(prior + "-" + "F" * len(order))),
        ):
            for n in LABELS:
                if ref[n] != answer[n]:
                    diff[(mode, n, int(ref[n]), int(answer[n]))] += 1
    print(dict(totals), len(issues), "differences", issues[:4], dict(diff), flush=True)
    require(not issues, "differences")


def main(root, b, mode, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def stamp():
        return [digest(p.read_bytes()) for p in (b, Path(shutil.which("NuSMV")))]

    require(stamp() == [BINARY, full.SOLVER] and mode in ("pilot", "main"), "tools")
    first, reg = panel()
    if mode == "main":
        prior = read((root / "pilot/results.json").read_bytes())
        check(prior, {k: reg[k] for k in first})
    path = root / mode
    if not audit:
        path.mkdir()
    selected = {k: r for k, r in reg.items() if (mode == "pilot") == (k in first)}
    data = {"pin": PIN, "tools": stamp(), "rows": {}}

    def task(k):
        return one(path, b, k, selected[k], audit)

    with ThreadPoolExecutor(4) as pool:
        for k, row in zip(selected, pool.map(task, selected), strict=True):
            data["rows"][k] = row
            if len(data["rows"]) % 500 == 0:
                print(len(data["rows"]), flush=True)
    require(stamp() == data["tools"], "changed")
    if not audit:
        dump(path / "results.json", data)
    require(read((path / "results.json").read_bytes()) == data, "group")
    check(data, selected)
    if mode == "main":
        data["rows"].update(prior["rows"])
        check(data, reg)
        out = root / "results.json.gz"
        if not audit:
            out.write_bytes(gzip.compress(encode(data), mtime=0))
        require(read(gzip.decompress(out.read_bytes())) == data, "packet")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        _, reg = panel()
        check(read(gzip.decompress((D / "results.json.gz").read_bytes())), reg)
    else:
        main(
            Path(sys.argv[1]).resolve(),
            Path(sys.argv[2]).resolve(),
            sys.argv[3],
            "--audit" in sys.argv,
        )
