"""Same input and states, two different CTL quantifier placements."""

import re
import sys
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v169"), str(V / "v171")]
from check169 import bind, check_witness
from design181 import digest, dump, generate, need, plan
from measure import evaluate, read, run

PIN = "6f9ec12fd192a0f5f3e5842765227bd5e0b918aa97785ffbc44bc61284474e79"


def queries(m, _):
    spec, ids = bind(m)
    spec["checkpoint"] = (
        f"(pc_j0 = s2 & pc_j1 = waiting & {ids['old']} & {ids['old']}_untrusted & !{ids['new']})"
    )
    spec["final_checkpoint"] = "((pc_j0 = done | pc_j0 = failed) & pc_j1 = waiting)"
    return spec


def validate(m, a, blocks):
    _, ids = bind(m)
    return {
        name: check_witness(blocks[name], m, name, ids)
        for name in ("old", "new", "p2", "write")
        if a[name]
    }


def nested(base, d, k, audit):
    with zipfile.ZipFile(base / (k + ".zip")) as z:
        core, sep, original = (
            z.read("query.smv").decode().partition("CTLSPEC AG !req165_initial;")
        )
    need(
        sep
        and all(
            x.startswith("CTLSPEC AG !req165_")
            for x in original.splitlines()
            if x.strip()
        ),
        "layout",
    )
    extra = {"branch": "checkpoint", "late_branch": "final_checkpoint"}
    tests = {
        name: f"AG !(req165_{site} & (EF req165_old) & (EF req165_new))"
        for name, site in extra.items()
    }
    text = (
        core
        + "CTLSPEC FALSE;\n"
        + "".join("CTLSPEC " + expr + ";\n" for expr in tests.values())
    )
    w = d / k
    if not audit:
        w.mkdir()
        (w / "probe.smv").write_text(text)
        dump(w / "rc.json", run(["NuSMV", "-ctt", "-dynamic", "probe.smv"], w, "ctl"))
    need(
        (w / "probe.smv").read_text() == text
        and read((w / "rc.json").read_bytes())["code"] == 0,
        "execution",
    )
    body = (w / "ctl.log").read_text()
    need(
        "No deadlock state exists" in body
        and not re.search(r"\b(error|undefined|fatal|aborting)\b", body, re.IGNORECASE),
        "log",
    )
    specs = re.findall(
        r"^-- specification (.+?)\s+is (true|false)\s*$", body, re.MULTILINE
    )
    need(len(specs) == 3 and ("FALSE", "false") in specs, "initial")
    answers = {}
    for name, site in extra.items():
        # Require the exact parenthesization emitted by this NuSMV version.
        rendered = f"AG !((req165_{site} & EF req165_old) & EF req165_new)"
        [v] = [v for s, v in specs if s == rendered]
        answers[name] = v == "false"
    return {"answers": answers, "sha": digest(body.encode())}


def main(root, b, audit):
    p = root / "plan.json"
    need(read(p.read_bytes()) == plan(), "design")
    labels, stages = evaluate(
        p, root / "standard", b, audit, PIN, generate, queries, validate
    )
    dst = root / "nested"
    if not audit:
        dst.mkdir()

    def perform(k):
        if "unknown" in stages[k]:
            return {"unknown": stages[k]["unknown"]}
        try:
            result = nested(root / "standard", dst, k, audit)
            result["answers"].update(stages[k]["answers"])
            return result
        except (KeyError, ValueError) as e:
            return {"unknown": str(e)}

    with ThreadPoolExecutor(4) as pool:
        rows = dict(zip(labels, pool.map(perform, labels), strict=True))
    summary = {
        "pin": PIN,
        "unknown": {},
        "mismatch": [],
        "free": Counter(),
        "fixed": Counter(),
        "separate_only": [],
        "partition_errors": [],
    }
    for k, row in rows.items():
        if "unknown" in row:
            summary["unknown"][k] = row["unknown"]
            continue
        a = row["answers"]
        if a != labels[k]["expected"]:
            summary["mismatch"].append(k)
        c = summary["free" if k.endswith("free") else "fixed"]
        c["n"] += 1
        for name, v in a.items():
            c[name] += v
        c["separate"] += a["old"] and a["new"]
        if a["old"] and a["new"] and not a["branch"]:
            summary["separate_only"].append(k)
        if not k.endswith("free"):
            continue
        pair = [rows[k.replace("free", x)].get("answers") for x in ["topic", "other"]]
        if all(pair) and any(
            v != (pair[0][tag] or pair[1][tag]) for tag, v in a.items()
        ):
            summary["partition_errors"].append(k)
    for name, record in [("answers", rows), ("results", summary)]:
        dest = root / (name + ".json")
        if not audit:
            dump(dest, record)
        need(record == read(dest.read_bytes()), name)
    print(
        summary["free"],
        summary["separate_only"],
        summary["mismatch"],
        Counter(summary["unknown"].values()),
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]).resolve(), "--audit" in sys.argv)
