"""Keep repository choices frozen per initial state. Check each fixed realization independently."""

import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from design418 import (
    NAMES,
    PILOT,
    D,
    encode,
    group,
    key,
    registration,
    settings,
    sha,
    source,
)

sys.path.insert(0, str(D.parent / "v375"))
from run375 import dump, need, original, read, run

TOOLS = [
    (D.parent / "v415/compiler.sha256").read_text().strip(),
    "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f",
]


def queries(smv, meta):
    p = "delivery_object_0"
    names = {
        "gain": f"no_{p}_saved_entry_gain",
        "plain": f"no_{p}_saved_entry_plain",
        "shared_save": f"no_{p}_saved_entry_both_received",
        "shared_send": f"no_{p}_sent_entry_both_received",
        "write_receipt": "no_pr_object_restored_contents_write",
        "restored": "no_pr_object_restored",
        "missing": f"no_{p}_saved_entry_missing",
        "three": f"no_{p}_saved_entry_three",
    }
    m = read(meta)
    need(
        len(m["objects"]) == 1
        and len(m["object_receipts"]) == 2
        and m["objects"][0]["name"] == "report"
        and [x["code"] for x in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        "scope",
    )
    need(
        all(
            m["variables"][n]["kind"] == "FROZENVAR"
            for n in ("repository_default_write", "send_write_tokens")
        ),
        "frozen",
    )
    props = {label: m["properties"][n] for label, n in names.items()}
    body, sep, tail = smv.partition(b"CTLSPEC NAME ")
    need(
        sep
        and all(line.startswith(sep) for line in (sep + tail).splitlines())
        and all(
            smv.count(f"CTLSPEC NAME {n} := {props[l]};\n".encode()) == 1
            for l, n in names.items()
        ),
        "queries",
    )
    props["shared_initial"] = f"!(EF {p}_gain & EF {p}_plain)"
    return body + b"CTLSPEC FALSE;\n" + "".join(
        f"CTLSPEC {q};\n" for q in props.values()
    ).encode(), props


def rows(stage):
    need(stage in ("pilot", "rest"), "stage")
    return {key(a): a for a in settings() if (key(a) in PILOT) == (stage == "pilot")}


def check(doc, part, ref):
    need(
        doc["pin"] == sha(encode(ref))
        and doc["tools"] == TOOLS
        and doc["rows"].keys() == rows(part).keys(),
        "scope",
    )
    for k, r in doc["rows"].items():
        need(encode(r["answers"]) == encode(ref[k][1]), (k, r["answers"], ref[k][1]))
        need(
            all(
                len(bytes.fromhex(r[t])) == 32 for t in ("model", "map", "probe", "log")
            ),
            "fingerprints",
        )
    print(part, len(doc["rows"]), flush=True)


def reconcile(results, ref):
    need(results.keys() == ref.keys() and len(results) == 432, "sample")
    out = Counter()
    example = {}
    for k, r in results.items():
        x = r["answers"]
        choices = ref[k][2]
        realized = [results[j]["answers"] for j in choices]
        need(x == {n: max(v[n] for v in realized) for n in NAMES}, "existential union")
        need(
            x["shared_initial"] == int(any(v["gain"] and v["plain"] for v in realized)),
            "same settings",
        )
        case = group(x)
        example.setdefault(case, k)
        out["all"] += 1
        out[case] += 1
        out["fixed" if len(choices) == 1 else "free"] += 1
        out["receiver_write_without_gain_possible"] += (
            x["write_receipt"] and not x["gain"]
        )
    print(dict(out), example, flush=True)
    print({n: sum(r["answers"][n] for r in results.values()) for n in NAMES})


def main(root, b, stage, audit, ref):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def tools():
        return [sha(t.read_bytes()) for t in (b, Path(shutil.which("NuSMV")))]

    need(tools() == TOOLS, "pin")
    if stage == "rest":
        earlier = read((root / "pilot/results.json").read_bytes())
        check(earlier, "pilot", ref)
    d = root / stage
    if not audit:
        d.mkdir()

    def one(pair):
        k, args = pair
        y = source(*args)
        wd = d / k
        smv, meta = original(wd, b, y, audit)
        probe, props = queries(smv, meta)
        result = run(wd / "checks", probe, props, ref[k][1], read(meta), 180, audit)
        need(not result.get("unknown"), (k, result))
        return k, {
            "model": sha(smv),
            "map": sha(meta),
            "probe": sha(probe),
            "log": result["log"],
            "answers": result["answers"],
        }

    with ThreadPoolExecutor(5) as pool:
        measured = dict(pool.map(one, rows(stage).items()))
    doc = {"tools": tools(), "rows": measured, "pin": sha(encode(ref))}
    if not audit:
        dump(d / "results.json", doc)
    need(read((d / "results.json").read_bytes()) == doc, "readback")
    check(doc, stage, ref)
    if stage == "rest":
        reconcile(measured | earlier["rows"], ref)


if __name__ == "__main__":
    ref = registration()
    need(encode(ref) == (D / "expected.json").read_bytes(), "registration")
    if len(sys.argv) > 1:
        main(
            Path(sys.argv[1]),
            Path(sys.argv[2]).resolve(),
            sys.argv[3],
            "--audit" in sys.argv,
            ref,
        )
    else:
        results = {}
        for stage in ("pilot", "rest"):
            data = read((D / (stage + ".json")).read_bytes())
            check(data, stage, ref)
            results.update(data["rows"])
        reconcile(results, ref)
