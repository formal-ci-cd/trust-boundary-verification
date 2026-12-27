"""Forecast the complete projected result set before joining any recipient evidence."""

import shutil
import subprocess
import sys
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / "v531"), str(V / "v554")]
from check531 import ands, atom
from check554 import verify
from observe531 import digest, encode, need, read_file

PRE = ("any", "a0", "a1", "a0z0", "a0z1", "a1z0", "a1z1")
ENDS = ("00", "01", "10", "11")


def formula():
    defs = {
        "finished": "(pc_j0 in {done,failed,skipped,cancelled} & pc_j1 in {done,failed,skipped,cancelled})"
    }
    q = {"init": "FALSE"}
    success = atom("success")
    for bits in ENDS:
        r, a = bits
        terms = [
            "pc_j0 = done",
            "pc_j1 = done",
            "outcome_j0_s1 = " + success,
            ("!" if r == "0" else "") + "object_0",
            ("!" if r == "0" else "") + "object_receipt_0",
            ("!" if a == "0" else "") + "object_0_member_" + atom("a.txt") + "_present",
            ("!" if a == "0" else "") + "member_receipt_0",
            ("!" if a == "0" else "") + "file_j1_" + atom("/workspace/recv/a.txt"),
        ]
        for i, flag in enumerate(bits):
            terms.extend(
                [
                    f"outcome_j1_s{i} = "
                    + atom("success" if flag == "1" else "failure"),
                    f"conclusion_j1_s{i} = " + success,
                ]
            )
        defs["out" + bits] = ands(terms)
    defs["other"] = "(finished & !(((out00 | out01) | out10) | out11))"
    for key in PRE:
        given = ["pc_j0 = s1", "outcome_j0_s0 = " + success]
        if key != "any":
            given.append(
                ("!" if key[1] == "0" else "")
                + "file_j0_"
                + atom("/workspace/out/a.txt")
            )
            if len(key) == 4:
                given.append(("!" if key[3] == "0" else "") + "artifact_other_j0_0")
        defs[key] = ands(given)
        q[key + "_exists"] = f"AG !{key}"
        q[key + "_stuck"] = f"AG !({key} & !(EF finished))"
        q[key + "_other"] = f"AG !({key} & EF other)"
        for bits in ENDS:
            q[key + "_" + bits] = f"AG !({key} & EF out{bits})"
    text = (
        "\nDEFINE\n"
        + "".join(f"  {k} := {v};\n" for k, v in defs.items())
        + "".join(f"CTLSPEC NAME q{k} := {v};\n" for k, v in q.items())
    )
    return text.encode(), q


def decode(q, answers):
    need(
        set(q.values()) == set(answers)
        and len(q) == len(answers) == 50
        and all(type(x) is bool for x in answers.values())
        and answers["FALSE"] is False,
        "answers",
    )
    forecasts = {}
    for k in PRE:
        need(not answers[q[k + "_exists"]] and answers[q[k + "_stuck"]], "vacuous")
        forecasts[k] = [
            out for out in (*ENDS, "other") if not answers[q[k + "_" + out]]
        ]
        need(forecasts[k], k)
    return forecasts


def predict(b, d):
    d.mkdir()
    for f in ["source.yml", "reader.yml", "settings.json"]:
        shutil.copyfile(D / f, d / f)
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
        check=True,
    )
    m = read_file(d / "pair.smv.map.json")
    [a] = m["objects"]
    [r] = m["member_receipts"]
    need(
        [j["id"] for j in m["ir"]["jobs"]] == ["send", "collect"]
        and (a["id"], a["job"], a["step"]) == ("object_0", 0, 1)
        and (r["object"], r["received"], r["destination"], r["job"], r["step"])
        == ("object_0", "member_receipt_0", "/workspace/recv/a.txt", 1, 0),
        "route",
    )
    raw = (d / "pair.smv").read_bytes()
    extra, q = formula()
    solver = Path(shutil.which("NuSMV"))
    probe, answers = verify(solver, d, raw, extra, "forecast")
    result = {
        "inputs": {
            f: digest((d / f).read_bytes())
            for f in ["source.yml", "reader.yml", "settings.json"]
        },
        "compiler": digest(b.read_bytes()),
        "solver": digest(solver.read_bytes()),
        "model": digest(raw),
        "probe": probe,
        "ctl": digest(extra),
        "answers": answers,
        "forecast": decode(q, answers),
        "diagnostics": sorted({x["code"] for x in m["ir"]["diagnostics"]}),
    }
    (d / "predict.json").write_bytes(encode(result))
    print(result["forecast"])
    if (D / "predict.json").exists():
        same = read_file(D / "predict.json")
        need(
            encode(result)
            == encode(
                {**same, "compiler": result["compiler"], "solver": result["solver"]}
            ),
            "replay",
        )


if __name__ == "__main__":
    predict(*(Path(x).resolve() for x in sys.argv[1:]))
