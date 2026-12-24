"""Real Rust compiler and unprojected BDD checks for the predeclared parallel panel."""

import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v347"), str(V / "v338")]
from reference347 import digest, encode, inputs, registry
from trial338 import dump, original, read, require, run

PIN = "04da2d7db8fe666c20b67a972a32e89dbb204231356154b10d6a2ec9dd3e4020"
SOLVER = "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f"
PILOT = {"RR-01-01", "RHH-101-01", "HRHR-1001-10", "RRRR-0000-01"}


def stimuli():
    r = registry()
    require(
        len(r) == 480
        and digest(encode(r)) == PIN
        and sum(len(v["expected"]) for v in r.values()) == 18400,
        "registration",
    )
    return r


def questions(k, m, raw, want):
    layout, soft, _ = k.split("-")
    jobs = m["ir"]["jobs"]
    ids = {j["id"]: i for i, j in enumerate(jobs)}
    require(
        len(jobs) == 3
        and ids["publish"] == 0
        and jobs[0]["run"] == 0
        and {j["run"] for j in jobs[1:]} == {1},
        "identity",
    )
    require(
        m["primary_property"] == "no_pr_artifact_boundary"
        and m["disable_cancel_input"]
        and m["require_artifact_selection"]
        and [d["code"] for d in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        "scope",
    )
    children = jobs[0]["steps"][1:]
    require(len(children) == len(layout), "expanded count")
    for i, (step, flag) in enumerate(zip(children, soft, strict=True)):
        require(
            step["parallel"] == {"first": 1, "count": len(layout)}
            and step["continue_on_error"] == (flag == "1")
            and step["source"].endswith(f".steps[1].parallel[{i}]"),
            "origin",
        )
    require(m["variables"]["parallel_choice_j0_s1"]["kind"] == "IVAR", "live ordering")
    owns = {o["id"]: o for o in m["objects"]}
    require(
        len(owns) == len(layout)
        and {o["step"] for o in owns.values()} == set(range(1, len(layout) + 1))
        and all(
            o["job"] == 0
            and o["name"] == ("report" if layout[o["step"] - 1] == "R" else "helper")
            for o in owns.values()
        ),
        "generations",
    )
    extras = {
        "sender_failed": "pc_j0 = failed",
        "terminal_without_receipt": "boundary_outcome_end & !pr_object_restored",
    }
    dest = {}
    for reader in ("success", "failure"):
        markers = {}
        for t in m["object_receipts"]:
            if t["job"] != ids["on" + reader]:
                continue
            i = owns[t["object"]]["step"] - 1
            flag = t["received"] + "_pr_restored"
            require(
                t["step"] == 0
                and layout[i] == "R"
                and i not in markers
                and flag in m["variables"],
                "transfer",
            )
            markers[i] = flag
            extras[f"child{i}_{reader}"] = flag
        require(len(markers) == layout.count("R"), "count")
        dest[reader] = extras["to_" + reader] = "(" + " | ".join(markers.values()) + ")"
    require(len(m["object_receipts"]) == layout.count("R") * 2, "receipt count")
    extras["joint"] = dest["success"] + " & " + dest["failure"]
    props = {n: m["properties"][n] for n in want if n not in extras}
    text = raw.decode()
    core, sep, tail = text.partition("CTLSPEC NAME ")
    require(
        sep
        and all(v.startswith(sep) for v in (sep + tail).splitlines())
        and "obs346_" not in text,
        "model",
    )
    require(
        len(props) == 29
        and all(
            text.count(f"CTLSPEC NAME {n} := {expr};\n") == 1
            for n, expr in props.items()
        ),
        "registered queries",
    )
    core += "DEFINE\n"
    for name, expr in extras.items():
        core += f"  obs346_{name} := {expr};\n"
        props[name] = "AG !obs346_" + name
    require(props.keys() == want.keys(), "names")
    return (
        core + "CTLSPEC FALSE;\n" + "".join(f"CTLSPEC {x};\n" for x in props.values())
    ).encode(), props


def one(root, b, k, r, audit):
    d = root / k
    if not audit:
        d.mkdir()
    y = inputs(k)
    require({n: digest(v) for n, v in y.items()} == r["inputs"], "input")
    raw, mapping = original(d / "source", b, y, audit)
    m = read(mapping)
    smv, props = questions(k, m, raw, r["expected"])
    rec = run(d / "checked", smv, props, r["expected"], m, 43200, audit)
    if not audit:
        dump(d / "record.json", rec)
    require(read((d / "record.json").read_bytes()) == rec, "observation")
    require("unknown" not in rec and not rec["timeout"] and rec["exit"] == 0, k)
    bits = "".join(str(rec["answers"][n]) for n in sorted(r["expected"]))
    return [bits, digest(raw), digest(mapping), digest(smv), rec["log"]]


def check(data, reg):
    require(
        data["pin"] == PIN
        and data["solver"] == SOLVER
        and len(data["binary"]) == 64
        and data["rows"].keys() == reg.keys(),
        "inventory",
    )
    mismatch = []
    answers = {}
    for k, r in data["rows"].items():
        bits, *proof = r
        labels = sorted(reg[k]["expected"])
        require(
            len(proof) == 4
            and all(len(h) == 64 and len(bytes.fromhex(h)) == 32 for h in proof),
            "proof",
        )
        require(set(bits) <= {"0", "1"} and len(bits) == len(labels), "completeness")
        answers[k] = {n: x == "1" for n, x in zip(labels, bits, strict=True)}
        mismatch.extend(
            (k, n) for n, x in answers[k].items() if x != reg[k]["expected"][n]
        )
    print(
        len(reg),
        "settings",
        sum(map(len, answers.values())),
        "questions",
        len(mismatch),
        "differences",
        mismatch[:3],
        flush=True,
    )
    require(not mismatch, "differences")
    return answers


def main(root, b, group, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    solver = Path(shutil.which("NuSMV"))

    def hashes():
        return digest(b.read_bytes()), digest(solver.read_bytes())

    tool, solver_id = hashes()
    require(solver_id == SOLVER and group in ("pilot", "main"), "solver")
    all_rows = stimuli()
    trial = root / group
    if group == "main":
        prior = read((root / "pilot/results.json").read_bytes())
        check(prior, {k: all_rows[k] for k in PILOT})
        require(prior["binary"] == tool, "tool")
    if not audit:
        trial.mkdir()
    chosen = {k: r for k, r in all_rows.items() if (k in PILOT) == (group == "pilot")}
    rows = {}
    with ThreadPoolExecutor(5) as pool:
        tasks = {pool.submit(one, trial, b, k, r, audit): k for k, r in chosen.items()}
        for job in as_completed(tasks):
            key = tasks[job]
            rows[key] = job.result()
            if not audit and len(rows) % 100 == 0:
                print(len(rows), flush=True)
    require(hashes() == (tool, solver_id), "tools changed")
    result = {"rows": rows, "binary": tool, "solver": solver_id, "pin": PIN}
    if not audit:
        dump(trial / "results.json", result)
    require(read((trial / "results.json").read_bytes()) == result, "stored")
    check(result, chosen)
    if group == "main":
        result["rows"].update(prior["rows"])
        check(result, all_rows)
        if not audit:
            dump(root / "results.json", result)
        require(result == read((root / "results.json").read_bytes()), "combined")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        archived = read(Path(__file__).with_name("results.json").read_bytes())
        require(
            archived["binary"]
            == "00c5e86460ad649a30771ee4b901859670103d38a1dfcfdb9f262c9b85ea450a",
            "archived version",
        )
        check(archived, stimuli())
    else:
        main(
            Path(sys.argv[1]).resolve(),
            Path(sys.argv[2]).resolve(),
            sys.argv[3],
            "--audit" in sys.argv,
        )
