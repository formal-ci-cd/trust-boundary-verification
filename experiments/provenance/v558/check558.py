"""Two-run, sender-conditioned validation with no assumption about successful receipt."""

import itertools
import json
import shutil
import subprocess
import sys
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / "v554"), str(V / "v539"), str(V / "v531")]
from check531 import ands, atom
from check554 import verify
from design539 import ensure, inputs, sha
from observe531 import encode, read_file

NAMES = ("a.txt", "b.txt", "c.txt")
MASKS = range(1, 8)


def grid():
    return itertools.product(
        ("receive", "skip", "deny"), (False, True), (False, True), range(8)
    )


def key(mode, fork, write, mask):
    return f"{mode}_{int(fork)}{int(write)}_{mask}"


def make(mode, fork, write, mask):
    # Zero denotes an opaque generator, not the empty file set.
    files = inputs("once", "success", mode != "skip", mode != "deny", write, fork)
    cfg = json.loads(files["settings.json"])
    cfg.update(trace_member_receipts=True, assume_upload_input=True)
    files["settings.json"] = encode(cfg)
    body = "\n".join(
        f"echo text > out/{f}" for i, f in enumerate(NAMES) if mask & (1 << i)
    )
    if not mask:
        body = "python3 generate_notes.py"
    files["source.yml"] = (
        files["source.yml"]
        .replace(
            b"echo alpha > note.txt",
            (
                "|\n          mkdir -p out\n          "
                + body.replace("\n", "\n          ")
            ).encode(),
        )
        .replace(b"path: note.txt", b"path: out/")
    )
    files["source.yml"] += "".join(
        f"      - run: cat out/{f}\n        continue-on-error: true\n" for f in NAMES
    ).encode()
    files["reader.yml"] += "".join(
        f"      - run: cat shelf/{f}\n        continue-on-error: true\n" for f in NAMES
    ).encode()
    return files


def compile_pair(b, d, files):
    d.mkdir()
    for k, raw in files.items():
        (d / k).write_bytes(raw)
    with (d / "compile.log").open("xb") as log:
        subprocess.run(
            [
                b,
                "compile",
                "source.yml",
                "reader.yml",
                "--scenario",
                "settings.json",
                "--output",
                "pair.smv",
            ],
            cwd=d,
            stdout=log,
            stderr=log,
            check=True,
        )
    return (d / "pair.smv").read_bytes(), read_file(d / "pair.smv.map.json")


def sign(bit, x):
    return ("" if bit else "!") + x


def projection(mode, fork, write, mask):
    take = mode == "receive"
    defs = {
        "finished_pair": "(pc_j0 in {done,failed,skipped,cancelled} & pc_j1 in {done,failed,skipped,cancelled})"
    }
    q = {"FALSE": False}
    for k in range(8):
        pre = ["pc_j0 = s1", "outcome_j0_s0 = " + atom("success")]
        end = [
            "object_0",
            sign(take, "object_receipt_0"),
            sign(take and fork, "pr_object_restored"),
            sign(take and fork and write, "pr_artifact_boundary"),
        ]
        for i, f in enumerate(NAMES):
            bit = k & (1 << i)
            pre.append(sign(bit, "file_j0_" + atom("/workspace/out/" + f)))
            end.extend(
                [
                    sign(bit, "object_0_member_" + atom(f) + "_present"),
                    sign(bit and take, "member_receipt_" + str(i)),
                    sign(bit and take, "file_j1_" + atom("/workspace/shelf/" + f)),
                ]
            )
        defs[f"given{k}"] = ands(pre)
        # No commitment on an opaque generator's empty named set.
        if mask or k:
            q[f"AG !given{k}"] = bool(mask and mask != k)
        if not k or (mask and k != mask):
            continue
        defs[f"result{k}"] = ands(end)
        q[f"AG !(given{k} & !(EF finished_pair))"] = True
        q[f"AG !(given{k} & EF (finished_pair & result{k}))"] = False
        q[f"AG !(given{k} & EF (finished_pair & !result{k}))"] = True
        q[f"AG !(given{k} & EF pr_artifact_boundary)"] = not (take and fork and write)
    extra = "\nDEFINE\n" + "".join(f"  {k} := {v};\n" for k, v in defs.items())
    extra += "".join(f"CTLSPEC NAME test{i} := {k};\n" for i, k in enumerate(q))
    return extra.encode(), q


def schema(m, mask):
    jobs = m["ir"]["jobs"]
    ensure(
        [j["id"] for j in jobs] == ["send", "collect"]
        and jobs[0]["steps"][0]["operations"][0]["kind"]
        == ("Program" if mask else "Opaque"),
        "generator",
    )
    [obj] = m["objects"]
    [recv] = m["object_receipts"]
    ensure(
        (obj["id"], obj["job"], obj["step"], obj["path"])
        == ("object_0", 0, 1, "/workspace/out")
        and (recv["object"], recv["job"], recv["step"], recv["received"])
        == ("object_0", 1, 0, "object_receipt_0"),
        "object",
    )
    for i, (f, member, received) in enumerate(
        zip(NAMES, m["members"], m["member_receipts"], strict=True)
    ):
        ensure(
            member["object"] == received["object"] == "object_0"
            and member["relative_path"] == received["relative_path"] == f
            and member["presence"] == "object_0_member_" + atom(f) + "_present"
            and (
                received["job"],
                received["step"],
                received["destination"],
                received["received"],
            )
            == (1, 0, "/workspace/shelf/" + f, f"member_receipt_{i}"),
            "binding",
        )
        for j, folder in enumerate(("out", "shelf")):
            p = f"/workspace/{folder}/{f}"
            ensure(m["variables"][f"file_j{j}_" + atom(p)]["source"] == p, "name")


def record(b, out):
    solver = Path(shutil.which("NuSMV"))
    out.mkdir()
    rows = {}
    for case in grid():
        label = key(*case)
        path = out / label
        files = make(*case)
        extra, q = projection(*case)
        raw, m = compile_pair(b, path, files)
        schema(m, case[-1])
        probe, actual = verify(solver, path, raw, extra, "check")
        ensure(set(actual) == set(q), [label, set(actual) ^ set(q)])
        rows[label] = {
            "inputs": {k: sha(x) for k, x in files.items()},
            "model": sha(raw),
            "probe": probe,
            "ctl": sha(extra),
            "answers": [actual[k] for k in q],
            "diagnostics": sorted({x["code"] for x in m["ir"]["diagnostics"]}),
        }
    doc = {
        "compiler": sha(b.read_bytes()),
        "solver": sha(solver.read_bytes()),
        "rows": rows,
    }
    (out / "checks.json").write_bytes(encode(doc))
    return doc


def audit(data):
    rows = data["rows"]
    ensure(set(rows) == {key(*case) for case in grid()}, "roster")
    mismatch = []
    count = positive = 0
    for case in grid():
        label = key(*case)
        row = rows[label]
        files = make(*case)
        extra, q = projection(*case)
        ensure(
            row["inputs"] == {k: sha(x) for k, x in files.items()}
            and row["ctl"] == sha(extra),
            "inputs and CTL",
        )
        for x, val in zip(q, row["answers"], strict=True):
            if val is not q[x]:
                mismatch.append((label, x, val))
            if "EF pr_artifact_boundary" in x and val is False:
                positive += 1
            count += 1
    print(
        len(rows),
        "models",
        count,
        "answers",
        positive,
        "P2 positive cells",
        len(mismatch),
        "differences",
        mismatch[:3],
    )
    ensure(not mismatch and count == 1524 and positive == 14, "unexpected answers")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        new = record(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
        audit(new)
        if (D / "checks.json").is_file():
            ensure(
                new["rows"] == read_file(D / "checks.json")["rows"], "replay differs"
            )
    else:
        audit(read_file(D / "checks.json"))
