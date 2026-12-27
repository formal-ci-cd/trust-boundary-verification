"""Pre-upload CTL: test both feasibility and conservation without restricting any download."""

import shutil
import subprocess
import sys
from pathlib import Path

from check556 import ands, atom, digest, encode, need, read_file
from log539 import log_values


def generate(m):
    need([j["id"] for j in m["ir"]["jobs"]] == ["build", "consume"], "order")
    need(
        [j["operations"][0]["kind"] for j in m["ir"]["jobs"][0]["steps"]]
        == ["Checkout", "Opaque", "Upload"],
        "shape",
    )
    state = {
        "complete": "(pc_j0 in {done,failed,skipped,cancelled} & pc_j1 in {done,failed,skipped,cancelled})"
    }
    pushed = [
        "base_branch_r0 = " + atom("observe-generation-556"),
        "default_branch_r0 = " + atom("main"),
    ]
    q = {}
    for name, bits in (
        ("zero", (0, 0)),
        ("a", (1, 0)),
        ("b", (0, 1)),
        ("both", (1, 1)),
    ):
        pre = [*pushed, "pc_j0 = s2", "outcome_j0_s1 = " + atom("success")]
        post = ["pc_j0 = done", "pc_j1 = done", "object_0", "object_receipt_0"]
        for st in ["j0_s0", "j0_s1", "j0_s2", "j1_s0"]:
            post.extend(
                [
                    kind + "_" + st + " = " + atom("success")
                    for kind in ("conclusion", "outcome")
                ]
            )
        members = []
        sink = ["object_receipt_0"]
        for i, (f, bit) in enumerate(zip(["a.txt", "b.txt"], bits, strict=True)):
            mark = "" if bit else "!"
            src = "file_j0_" + atom("/workspace/out/" + f)
            dst = "file_j1_" + atom("/workspace/recv/" + f)
            [member] = [r for r in m["members"] if r["relative_path"] == f]
            [r] = [r for r in m["member_receipts"] if r["relative_path"] == f]
            need(
                src in m["variables"]
                and dst in m["variables"]
                and r["object"] == member["object"] == "object_0"
                and r["destination"] == "/workspace/recv/" + f,
                "binding",
            )
            pre.append(mark + src)
            members.append(mark + member["presence"])
            sink.append(mark + r["received"])
            post.extend(
                [
                    mark + dst,
                    f"outcome_j1_s{i + 1} = " + atom("success" if bit else "failure"),
                    f"conclusion_j1_s{i + 1} = " + atom("success"),
                ]
            )
            if bit:
                post.append(dst + "_shared")
        state["prem_" + name] = ands(pre)
        state["sink_" + name] = ands(sink)
        state["end_" + name] = ands([*post, *members, *sink])
        q["exists_" + name] = f"AG !prem_{name}"
        q["ok_" + name] = f"AG !(prem_{name} & EF end_{name})"
        q["bad_" + name] = f"AG !(prem_{name} & EF (complete & !end_{name}))"
        q["lost_" + name] = f"AG !(prem_{name} & EF (complete & !object_receipt_0))"
    for src in ("zero", "a", "b", "both"):
        q["blocked_" + src] = f"AG !(prem_{src} & !(EF complete))"
        for dst in ("zero", "a", "b", "both"):
            if src == dst:
                continue
            q[f"pair_{src}_{dst}"] = f"AG !(prem_{src} & EF (complete & sink_{dst}))"
    for key, condition in [
        ("other", "upload_j0_s2_available"),
        ("filtered", "upload_j0_s2_empty & !upload_j0_s2_input_empty"),
        ("empty", "upload_j0_s2_input_empty"),
    ]:
        state[key + "_only"] = ands(["prem_zero", condition])
        for name, test in [
            ("seen", "TRUE"),
            ("receipt", "EF (complete & object_receipt_0)"),
            ("without", "EF (complete & !object_receipt_0)"),
            ("blocked", "!(EF complete)"),
        ]:
            q[key + "_" + name] = f"AG !({key}_only & {test})"
    q["residue"] = "AG !(prem_zero & !((other_only | filtered_only) | empty_only))"
    q["overlap"] = (
        "AG !((other_only & (filtered_only | empty_only)) | (filtered_only & empty_only))"
    )
    # Mutation checks: swap the asserted receiver, or drop the sender facts.
    q["swap_a"] = "AG !(prem_a & EF (complete & !end_b))"
    q["swap_b"] = "AG !(prem_b & EF (complete & !end_a))"
    q["unconditioned"] = "AG !(complete & !(end_a | end_b))"
    return state, q


def run(b, root):
    d = root / "before-upload"
    d.mkdir()
    m = read_file(root / "pair.smv.map.json")
    state, q = generate(m)
    props = {"q_" + k: x for k, x in q.items()}
    core = b"".join(
        x
        for x in (root / "pair.smv").read_bytes().splitlines(keepends=True)
        if not x.startswith(b"CTLSPEC NAME ")
    )
    need(b"CTLSPEC" not in core, "core")
    raw = (
        core
        + (
            "\nDEFINE\n"
            + "".join(f"  {k} := {v};\n" for k, v in state.items())
            + "".join(f"CTLSPEC NAME {k} := {x};\n" for k, x in props.items())
        ).encode()
    )
    (d / "study.smv").write_bytes(raw)
    (d / "study.smv.map.json").write_bytes(
        encode({**m, "properties": props, "primary_property": "q_bad_a"})
    )
    rc = subprocess.run(
        [
            b,
            "verify",
            "study.smv",
            "--dependency-order",
            "--answers-only",
            "--timeout",
            "90",
            "--log",
            "solver.log",
        ],
        cwd=d,
        capture_output=True,
        check=False,
    )
    (d / "response").write_bytes(rc.stdout)
    need(rc.returncode == 0, rc.stderr[-120:])
    data = log_values((d / "solver.log").read_text(), rc.stdout.decode())
    need(set(data) == set(q.values()) and len(q) == len(data), "answers")
    doc = {
        "reach": {k: not data[x] for k, x in q.items()},
        "queries": q,
        "definitions": state,
        "probe": digest(raw),
        "compiler": digest(b.read_bytes()),
        "solver": digest(Path(shutil.which("NuSMV")).read_bytes()),
        "model": digest((root / "pair.smv").read_bytes()),
        "status": read_file(d / "response")["status"],
    }
    (root / "before.json").write_bytes(encode(doc))
    print(doc["reach"])


if __name__ == "__main__":
    run(*(Path(s).resolve() for s in sys.argv[1:]))
