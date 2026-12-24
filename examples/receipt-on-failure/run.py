"""Two offline workflow models. No workflow, shell step or Action is executed."""

import argparse
import json
import re
import shutil
import subprocess
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODES = ("foreground", "background")
MARK = "TBV379_"


def check(ok, label):
    if not ok:
        raise ValueError(label)


def digest(data):
    return sha256(data).hexdigest()


def inputs(mode):
    return {
        k: (HERE / (mode + ".yml" if k == "source.yml" else k)).read_bytes()
        for k in ("source.yml", "reader.yml", "settings.json")
    }


def properties():
    queries = {
        "initial": "FALSE",
        "separate": "!(EF (prepared & (EF ended_f) & (EF ended_r)))",
        "failed_received": "AG !ended_fr",
        "failed_empty": "AG !ended_fx",
        "passed_received": "AG !ended_sr",
        "boundary": "AG !pr_artifact_boundary",
        "difference": "AG !wrong_end",
    }
    return queries


def prepare(raw):
    body, sep, tail = raw.partition(b"CTLSPEC NAME ")
    check(
        sep and all(line.startswith(sep) for line in (sep + tail).splitlines()),
        "property boundary",
    )
    contexts = " & ".join(f"outcome_j0_s{i} = v70656e64696e67" for i in (1, 2, 3))
    definitions = f"""
DEFINE
  prepared := pc_j0 = s1 & {contexts};
  ended_f := boundary_outcome_end & pc_j0 = failed;
  ended_r := boundary_outcome_end & pr_object_restored;
  ended_fr := ended_f & ended_r;
  ended_fx := ended_f & !ended_r;
  ended_sr := ended_r & pc_j0 = done;
  wrong_end := boundary_outcome_end & (pr_artifact_boundary xor ended_fr);
"""
    calls = ["echo TBV379_begin", "read_model -i witness.smv", "go", "check_fsm"]
    for key, expr in properties().items():
        definitions += f"CTLSPEC NAME test379_{key} := {expr};\n"
        calls.extend([f"echo {MARK}{key}", f"check_ctlspec -P test379_{key}"])
    calls.extend(["echo TBV379_finish", "quit -x"])
    return body + definitions.encode(), ("\n".join(calls) + "\n").encode()


def parse(log):
    check(
        "No deadlock state exists" in log
        and not re.search(
            r"\b(error|undefined|aborting|fatal|syntax error)\b", log, re.IGNORECASE
        ),
        "totality or diagnostic",
    )
    pieces = re.split(r"^(?:NuSMV > )+TBV379_([a-z_]+)[ \t]*$", log, flags=re.MULTILINE)
    check(
        pieces[1::2] == ["begin", *properties(), "finish"],
        "missing or unexpected check",
    )
    obs = {}
    traces = {}
    for kind, block in zip(pieces[3:-2:2], pieces[4:-2:2], strict=True):
        [(expr, value)] = re.findall(
            r"^(?:NuSMV > )*-- specification (.*) is (true|false)\s*$", block, re.MULTILINE
        )
        allowed = {properties()[kind]}
        if kind == "separate":
            allowed.add("!(EF ((prepared & EF ended_f) & EF ended_r))")
            allowed.add("!EF (prepared & EF ended_f & EF ended_r)")
        check(expr.strip() in allowed, (kind, expr))
        obs[kind] = value == "false"
        if obs[kind] and kind in ("failed_received", "failed_empty", "passed_received"):
            traces[kind] = block
    check(obs.pop("initial"), "empty initial set")
    return obs, traces


def evaluate(root, mode, b, s):
    d = root / mode
    d.mkdir()
    for name, content in inputs(mode).items():
        (d / name).write_bytes(content)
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
        stdout=subprocess.DEVNULL,
        timeout=60,
    )
    raw = (d / "pair.smv").read_bytes()
    mapping = json.loads((d / "pair.smv.map.json").read_bytes())
    check(
        mapping["primary_property"] == "no_pr_artifact_boundary"
        and [x["code"] for x in mapping["ir"]["diagnostics"]]
        == ["cache-inventory-closed"],
        "unexpected assumptions",
    )
    smv, cmd = prepare(raw)
    (d / "witness.smv").write_bytes(smv)
    (d / "script.txt").write_bytes(cmd)
    result = subprocess.run(
        [s, "-int"],
        check=False,
        cwd=d,
        input=cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=120,
    )
    (d / "answers.log").write_bytes(result.stdout)
    check(result.returncode == 0, "NuSMV exit")
    obs, _ = parse(result.stdout.decode())
    return obs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    b = args.binary.resolve(strict=True)
    s = shutil.which("NuSMV")
    check(s, "NuSMV not found on PATH")
    args.output.mkdir()
    result = {}
    for mode in MODES:
        result[mode] = evaluate(args.output, mode, b, s)
    (args.output / "results.json").write_text(
        json.dumps(result, sort_keys=True, indent=2) + "\n"
    )
    print(
        "2番目の保存        別の実行を許す    同じ実行で失敗と復元    権限差のある復元"
    )
    for mode in MODES:
        r = result[mode]
        values = [
            "可" if r[k] else "不可"
            for k in ("separate", "failed_received", "boundary")
        ]
        print(
            "前景" if mode == "foreground" else "背景",
            " " * 12,
            "                  ".join(values),
        )
        check(
            not r["difference"], "terminal boundary differs from failure with receipt"
        )
    print("合成例での到達可能性．同名の先着が成功し，後着が失敗すると仮定．")
    print(args.output / "results.json")


if __name__ == "__main__":
    main()
