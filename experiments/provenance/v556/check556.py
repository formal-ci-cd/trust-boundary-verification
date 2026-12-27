"""One transition relation. Separate possible generation sets from their transfer outcomes."""

import itertools
import shutil
import subprocess
import sys
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / "v531"), str(V / "v539")]
from check531 import ands, atom, verify_probe
from log539 import log_values
from observe531 import digest, encode, need, read_file


def spec(m, scope):
    need([j["id"] for j in m["ir"]["jobs"]] == ["build", "consume"], "jobs")
    need(
        len(m["objects"]) == len(m["object_receipts"]) == 1
        and len(m["members"]) == len(m["member_receipts"]) == 2,
        "schema",
    )
    [obj] = m["objects"]
    [transfer] = m["object_receipts"]
    need(
        obj["id"] == transfer["object"]
        and transfer["job"] == 1
        and transfer["step"] == 0,
        "route",
    )
    members = {x["relative_path"]: x["presence"] for x in m["members"]}
    dest = {
        x["relative_path"]: x["received"]
        for x in m["member_receipts"]
        if x["object"] == obj["id"] and x["job"] == 1 and x["step"] == 0
    }
    need(set(members) == set(dest) == {"a.txt", "b.txt"}, "files")
    terms = {
        "terminal": "(pc_j0 in {done,failed,skipped,cancelled} & pc_j1 in {done,failed,skipped,cancelled})",
        "saved": f"(pc_j0 = done & {obj['id']})",
    }
    if scope == "pushed":
        terms["terminal"] = ands(
            [
                terms["terminal"],
                "base_branch_r0 = " + atom("observe-generation-556"),
                "default_branch_r0 = " + atom("main"),
            ]
        )
    done = terms["terminal"]
    received = transfer["received"]
    terms["joint"] = ands([done, "pc_j0 = done", "pc_j1 = done", obj["id"], received])
    terms["lost"] = ands([done, terms["saved"], "!" + received])
    terms["no_object"] = ands([done, "!" + obj["id"]])
    for tag, mask in zip(
        ("zero", "a", "b", "both"), ((0, 0), (1, 0), (0, 1), (1, 1)), strict=True
    ):
        bits = []
        hits = []
        reads = []
        for i, (name, bit) in enumerate(zip(("a.txt", "b.txt"), mask, strict=True)):
            v = "file_j1_" + atom("/workspace/recv/" + name)
            need(v in m["variables"], "destination")
            bits.append(("" if bit else "!") + members[name])
            hits.extend([("" if bit else "!") + dest[name], ("" if bit else "!") + v])
            if bit:
                hits.append(v + "_shared")
            reads.extend(
                [
                    f"outcome_j1_s{i + 1} = " + atom("success" if bit else "failure"),
                    f"conclusion_j1_s{i + 1} = " + atom("success"),
                ]
            )
        terms["source_" + tag] = ands([done, terms["saved"], *bits])
        terms["sink_" + tag] = ands([terms["joint"], *hits])
        terms["reads_" + tag] = ands([terms["sink_" + tag], *reads])
    for src, tgt in itertools.product(("zero", "a", "b", "both"), repeat=2):
        terms[f"pair_{src}_{tgt}"] = ands(
            [terms["source_" + src], terms["sink_" + tgt]]
        )
    closed = (
        "(("
        + members["a.txt"]
        + " & !"
        + members["b.txt"]
        + ") | (!"
        + members["a.txt"]
        + " & "
        + members["b.txt"]
        + "))"
    )
    terms["restricted"] = ands([done, terms["saved"], closed])
    terms["unexpected"] = ands(
        [
            terms["restricted"],
            f"!(({terms['reads_a']} & {terms['source_a']}) | ({terms['reads_b']} & {terms['source_b']}))",
        ]
    )
    return terms


def run(b, root):
    root.mkdir()
    for name in ("settings.json", "generation.yml"):
        shutil.copyfile(D / name, root / name)
    subprocess.run(
        [
            b,
            "compile",
            "generation.yml",
            "--scenario",
            "settings.json",
            "--output",
            "pair.smv",
        ],
        cwd=root,
        check=True,
        stdout=subprocess.DEVNULL,
    )
    m = read_file(root / "pair.smv.map.json")
    rows = {}
    for scope in ("all", "pushed"):
        sub = root / scope
        sub.mkdir()
        row = verify_probe(
            sub,
            b,
            scope,
            m,
            (root / "pair.smv").read_bytes(),
            spec(m, scope),
            read_file(D / "settings.json"),
            True,
            [(i["code"], i["message"]) for i in m["ir"]["diagnostics"]],
        )
        raw = log_values(
            (sub / "solver.log").read_text(), (sub / "response").read_text()
        )
        need(
            all(
                raw["AG !observed_" + k] is (not v) for k, v in row["positive"].items()
            ),
            "inversion",
        )
        rows[scope] = row
    data = {
        "compiler": digest(b.read_bytes()),
        "solver": digest(Path(shutil.which("NuSMV")).read_bytes()),
        "yaml": digest((D / "generation.yml").read_bytes()),
        "rows": rows,
    }
    (root / "results.json").write_bytes(encode(data))


if __name__ == "__main__":
    run(*(Path(v).resolve() for v in sys.argv[1:]))
