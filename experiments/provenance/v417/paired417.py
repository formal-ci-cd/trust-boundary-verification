"""A same-trace check of possession and explicit use, and a separate receipt-specific L2 check."""

import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from design417 import PILOT, D, cases, encode, manifest, sha

sys.path[:0] = [str(D.parent / v) for v in ("v375", "v353")]
import run375 as ctl
from public353 import SOLVER, dump, read, require, run

PINS = [(D.parent / "v415/compiler.sha256").read_text().strip(), SOLVER]


def props(m, mode):
    [obj] = m["objects"]
    require(
        obj["id"] == "object_0"
        and obj["job"] == 0
        and obj["step"] == 1
        and obj["name"] == "report",
        "source",
    )
    [member] = m["member_receipts"]
    require(
        (member["object"], member["job"], member["step"], member["destination"])
        == ("object_0", 1, 0, "/workspace/note.txt"),
        member,
    )
    [site] = [
        s
        for s in m["use_sites"]
        if s["job"] == 1
        and s["step"] == 2
        and s["kind"] == "file-read"
        and s["file"] == member["destination"]
    ]
    [rd] = [v for v in m["received_reads"]["explicit"] if v["site"] == site["symbol"]]
    if mode == "use":
        t = m["l2_target"]
        require(
            t["site"] == site["symbol"]
            and t["read_step"] == 2
            and t["scope"] == "contents"
            and t["receipt"]["destination"] == member["destination"]
            and t["receipt"]["object"] == member["object"],
            t,
        )
        return {"l2": "l2_target"}
    [rc] = m["object_receipts"]
    require(
        rc["object"] == "object_0" and rc["job"] == 1 and rc["step"] == 0, "receipt"
    )
    shared = rd["shared_read"]
    return {
        "restored": "pr_object_restored",
        "placed": member["received"],
        "boundary": "pr_artifact_boundary",
        "gain": "delivery_object_0_gain",
        "plain": "delivery_object_0_plain",
        "missing": "delivery_object_0_missing",
        "shared_read": shared,
        "same_history": f"boundary_outcome_end & {shared} & {member['untrusted']} & pr_artifact_boundary",
        "incorrect_use": f"{shared} & !({member['received']} & pr_object_restored)",
    }


def one(d, b, y, w, mode, audit):
    if not audit:
        d.mkdir()
        for n, v in y.items():
            (d / n).write_bytes(v)
    cmd = [
        str(b),
        "compile",
        "source.yml",
        "reader.yml",
        "--scenario",
        mode + ".json",
        "--output",
        "pair.smv",
    ]
    if not audit:
        dump(d / "call.json", run(cmd, d, "build"))
    call = read((d / "call.json").read_bytes())
    require(
        call["cmd"] == cmd
        and call["code"] == 0
        and all((d / n).read_bytes() == v for n, v in y.items()),
        (d, "build"),
    )
    smv = (d / "pair.smv").read_bytes()
    raw = (d / "pair.smv.map.json").read_bytes()
    m = read(raw)
    require(
        [a["code"] for a in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        m["ir"]["diagnostics"],
    )
    expressions = props(m, mode)
    definitions = "DEFINE\n" + "".join(
        f"  obs417_{n} := {expr};\n" for n, expr in expressions.items()
    )
    names = {n: f"AG !obs417_{n}" for n in expressions}
    core, mark, tail = smv.partition(b"CTLSPEC NAME ")
    require(
        mark
        and all(line.startswith(mark) for line in (mark + tail).splitlines())
        and b"obs417_" not in core,
        "queries",
    )
    probe = (
        core
        + definitions.encode()
        + b"CTLSPEC FALSE;\n"
        + "".join(f"CTLSPEC {v};\n" for v in names.values()).encode()
    )
    # L2-only models omit the empty object-receipt inventory. Only the variable
    # ordering helper needs a list. Keep the original model and map unchanged.
    order_info = m
    if "object_receipts" not in m:
        require(
            mode == "use"
            and not any(v.startswith("object_receipt_") for v in m["variables"]),
            "receipt inventory",
        )
        order_info = dict(m, object_receipts=[])
    observed = ctl.run(
        d / "checks", probe, names, {n: w[n] for n in names}, order_info, 180, audit
    )
    require(not observed.get("unknown"), (d, observed))
    return {
        "model": sha(smv),
        "map": sha(raw),
        "probe": sha(probe),
        "log": observed["log"],
        "answers": observed["answers"],
    }


def panel(group):
    require(group in ("pilot", "rest"), "group")
    return {k: (y, w) for k, y, w in cases() if (k in PILOT) == (group == "pilot")}


def check(doc, group):
    items = panel(group)
    require(
        doc["tools"] == PINS
        and doc["pin"] == sha(encode(manifest()))
        and doc["rows"].keys() == items.keys(),
        "cohort",
    )
    for k, rows in doc["rows"].items():
        expected = items[k][1]
        require(
            set(rows) == {"policy", "use"}
            and set(rows["use"]["answers"]) == {"l2"}
            and len(rows["policy"]["answers"]) == 9,
            k,
        )
        for row in rows.values():
            require(
                all(
                    len(bytes.fromhex(row[n])) == 32
                    for n in ("model", "map", "probe", "log")
                ),
                "records",
            )
        actual = rows["policy"]["answers"] | rows["use"]["answers"]
        require(encode(actual) == encode(expected), (k, actual, expected))
    print(group, len(items), flush=True)


def main(root, b, group, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def tools():
        return [sha(t.read_bytes()) for t in (b, Path(shutil.which("NuSMV")))]

    require(tools() == PINS, "tools")
    if group == "rest":
        check(read((root / "pilot/results.json").read_bytes()), "pilot")
    d = root / group
    if not audit:
        d.mkdir()
    caseset = panel(group)

    def work(k):
        y, w = caseset[k]
        return k, {
            mode: one(d / (k + "-" + mode), b, y, w, mode, audit)
            for mode in ("policy", "use")
        }

    with ThreadPoolExecutor(4) as pool:
        rows = dict(pool.map(work, sorted(caseset)))
    doc = {"tools": tools(), "pin": sha(encode(manifest())), "rows": rows}
    if not audit:
        dump(d / "results.json", doc)
    require(read((d / "results.json").read_bytes()) == doc, "replay")
    check(doc, group)


if __name__ == "__main__":
    require(encode(manifest()) == (D / "expected.json").read_bytes(), "inputs")
    if len(sys.argv) > 1:
        main(
            Path(sys.argv[1]),
            Path(sys.argv[2]).resolve(),
            sys.argv[3],
            "--audit" in sys.argv,
        )
    else:
        rows = {}
        for group in ("pilot", "rest"):
            doc = read((D / (group + ".json")).read_bytes())
            check(doc, group)
            rows.update(
                {
                    k: r["policy"]["answers"] | r["use"]["answers"]
                    for k, r in doc["rows"].items()
                }
            )
        print({n: sum(r[n] for r in rows.values()) for n in rows["1110"]})
