"""Test branching directly on generated models, without changing the transition part."""

import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from reference340 import LABELS, digest, encode, inputs, registry

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v328"), str(V / "v338")]
from test328 import run
from trial338 import STAMP, dump, original, read, require

PIN = "d64f074a30d945a2068e04d3acd57b362ae30b55547940ab165a080b707664ec"
FIRST = {"011101", "110101"}


def probe(m, model, expected):
    s = model.decode()
    prefix, sep, end = s.partition("CTLSPEC NAME ")
    require(sep and all(x.startswith(sep) for x in (sep + end).splitlines()), "form")
    require(
        m["disable_cancel_input"]
        and m["require_artifact_selection"]
        and m["primary_property"] == "no_pr_artifact_boundary"
        and not any(v.startswith("artifact_delete_") for v in m["variables"]),
        "assumptions",
    )
    require(
        [x["code"] for x in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        "diagnostics",
    )
    jobs = m["ir"]["jobs"]
    require(
        len(jobs) == 7 and {j["id"] for j in jobs if j["run"] == 0} == set(LABELS),
        "jobs",
    )
    objects = {o["id"]: o for o in m["objects"]}
    require(len(objects) == 5 and len(m["object_receipts"]) == 2, "sites")
    obs = {}
    for t in m["object_receipts"]:
        o = objects[t["object"]]
        require(
            (o["name"], jobs[o["job"]]["id"], o["step"], t["step"])
            == ("report", "publish", 1, 0),
            "generation",
        )
        obs[jobs[t["job"]]["id"]] = t["received"] + "_pr_restored"
    a, b = obs["onsuccess"], obs["onfailure"]
    require(a != b and {a, b} <= m["variables"].keys(), "distinct receivers")
    extra = {
        "to_success": a,
        "to_failure": b,
        "joint": a + " & " + b,
        "terminal_without_receipt": "boundary_outcome_end & !pr_object_restored",
    }
    props = {n: m["properties"][n] for n in expected if n not in extra}
    require(
        len(props) == 29
        and all(s.count(f"CTLSPEC NAME {k} := {v};\n") == 1 for k, v in props.items()),
        "generated CTL",
    )
    require("obs340_" not in s, "names")
    prefix += "DEFINE\n"
    for name, expr in extra.items():
        prefix += f"  obs340_{name} := {expr};\n"
        props[name] = "AG !obs340_" + name
    require(props.keys() == expected.keys(), "questions")
    raw = (
        prefix + "CTLSPEC FALSE;\n" + "".join(f"CTLSPEC {v};\n" for v in props.values())
    )
    return raw.encode(), props


def one(root, b, k, r, audit):
    path = root / k
    if not audit:
        path.mkdir()
    y = inputs(tuple(map(int, k)))
    require({n: digest(blob) for n, blob in y.items()} == r["inputs"], "inputs")
    raw, mapping = original(path / "source", b, y, audit)
    m = read(mapping)
    smv, props = probe(m, raw, r["expected"])
    obs = run(path / "full", smv, props, r["expected"], m, 43200, audit)
    rec = {
        "model": digest(raw),
        "map": digest(mapping),
        "specs": digest(encode(props)),
        "observation": obs,
    }
    if not audit:
        dump(path / "result.json", rec)
    require(read((path / "result.json").read_bytes()) == rec, "record")
    return rec


def check(data, reg):
    require(
        digest(encode(registry())) == data["pin"] == PIN
        and data["stamp"] == STAMP
        and reg.keys() == data["rows"].keys(),
        "inventory",
    )
    errors = []
    for k, r in data["rows"].items():
        v = r["observation"]
        require(
            "unknown" not in v
            and not v["timeout"]
            and v["exit"] == 0
            and len(v["log"]) == 64,
            k,
        )
        bits = v["answers"]
        require(
            bits.keys() == reg[k]["expected"].keys()
            and len(bits) == 33
            and all(type(x) is int and x in (0, 1) for x in bits.values()),
            "answers",
        )
        bad = sorted(n for n, val in bits.items() if val != reg[k]["expected"][n])
        require(bad == sorted(v["errors"]), "totals")
        if bad:
            errors.append((k, bad))
    print(len(reg), len(reg) * 33, "mismatch", len(errors), errors[:2], flush=True)
    require(not errors, "response mismatch")


def main(root, b, group, audit):
    def stamp():
        return [digest(x.read_bytes()) for x in (b, Path(shutil.which("NuSMV")))]

    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    reg = registry()
    require(digest(encode(reg)) == PIN and stamp() == STAMP, "inputs and binaries")
    require(group in ("first", "remaining"), "trial")
    if group == "remaining":
        check(
            read((root.parent / "first/results.json").read_bytes()),
            {k: reg[k] for k in FIRST},
        )
    todo = {k: v for k, v in reg.items() if (group == "first") == (k in FIRST)}
    if not audit:
        root.mkdir()
    rows = {}
    with ThreadPoolExecutor(4) as pool:
        jobs = {pool.submit(one, root, b, k, r, audit): k for k, r in todo.items()}
        for t in as_completed(jobs):
            rows[jobs[t]] = t.result()
            if len(rows) % 10 == 0:
                print(len(rows), flush=True)
    require(stamp() == STAMP, "tool changed")
    rec = {"pin": PIN, "stamp": STAMP, "rows": rows}
    if not audit:
        dump(root / "results.json", rec)
    require(rec == read((root / "results.json").read_bytes()), "recount")
    check(rec, todo)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        check(read(Path(__file__).with_name("results.json").read_bytes()), registry())
    else:
        main(
            Path(sys.argv[1]).resolve(),
            Path(sys.argv[2]).resolve(),
            sys.argv[3],
            "--audit" in sys.argv,
        )
