"""Offline comparisons. Never run workflow steps, use credentials, or contact GitHub."""

import argparse
import json
import re
import shutil
import subprocess
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
TRAITS = ("no_pr_artifact_boundary", "no_boundary_outcome_saved_entry_branch")
NAMES = ("free", "wait-first", "one", "two")


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def invoke(d, args, log):
    r = subprocess.run(
        args,
        cwd=d,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=180,
        check=False,
    )
    (d / log).write_bytes(r.stdout)
    require(r.returncode == 0, str(d / log))


def observation_program(raw, m):
    core, mark, tail = raw.partition(b"CTLSPEC NAME ")
    require(
        mark and all(line.startswith(mark) for line in (mark + tail).splitlines()),
        "expected generated CTL",
    )
    slots = {}
    for name in ("publish", "postA"):
        [slot] = [
            i
            for i, job in enumerate(m["ir"]["jobs"])
            if job["run"] == 0 and job["id"] == name
        ]
        slots[name] = f"pc_j{slot}"
    p, q = slots["publish"], slots["postA"]
    definitions = [
        f"  demo_pub := boundary_outcome_end & {p} = done;",
        f"  demo_missed := boundary_outcome_end & {q} != done;",
        "  demo_joint := demo_pub & demo_missed;",
    ]
    require(
        b"demo_" not in core and b"boundary_outcome_end :=" in core, "name or scope"
    )
    questions = ["FALSE", "AG !demo_pub", "AG !demo_missed", "AG !demo_joint"]
    text = ["DEFINE", *definitions, *["CTLSPEC " + f + ";" for f in questions]]
    return core + ("\n".join(text) + "\n").encode(), questions


def extra(text, questions):
    require(
        "No deadlock state exists" in text
        and not re.search(r"\b(error|undefined|aborting|fatal)\b", text, re.IGNORECASE),
        "totality",
    )
    entries = re.findall(r"^-- specification (.+) is (true|false)\s*$", text, re.MULTILINE)
    values = {q.strip(): v == "false" for q, v in entries}
    require(
        len(values) == len(entries) == len(questions)
        and set(values) == set(questions)
        and values["FALSE"],
        "missing answer or initial state",
    )
    return [values[q] for q in questions[1:]]


def trial(d, name, b, s):
    d.mkdir()
    for orig, local in (
        (name + ".yml", "source.yml"),
        ("reader.yml", "reader.yml"),
        ("settings.json", "settings.json"),
    ):
        shutil.copyfile(HERE / orig, d / local)
    invoke(
        d,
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
        "build.log",
    )
    m = read(d / "pair.smv.map.json")
    require(
        [r["code"] for r in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        "scope",
    )
    original = digest(d / "pair.smv")
    invoke(
        d,
        [
            b,
            "verify",
            "pair.smv",
            "--job-order",
            "--monolithic",
            "--timeout",
            "120",
            "--log",
            "check.log",
        ],
        "result.json",
    )
    result = read(d / "result.json")
    require(
        result["status"] == "completed-with-unknown-coverage"
        and result["initial_states_nonempty"]
        and result["ctl_initial_states_nonempty"],
        "domain",
    )

    def reached(key):
        [truth] = [
            r["value"]
            for r in result["properties"]
            if r["expression"] == m["properties"][key]
        ]
        require(type(truth) is bool, "missing verdict")
        return not truth

    probe, props = observation_program((d / "pair.smv").read_bytes(), m)
    (d / "extra.smv").write_bytes(probe)
    invoke(d, [s, "-dynamic", "-ctt", "-dcx", "extra.smv"], "extra.log")
    observations = extra((d / "extra.log").read_text(), props)
    require(original == digest(d / "pair.smv"), "changed source model")
    return {
        "model": original,
        "answers": [*(reached(k) for k in TRAITS), *observations],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    b = args.binary.resolve(strict=True)
    s = shutil.which("NuSMV")
    require(s, "NuSMV not found")
    args.output.mkdir()
    report = {n: trial(args.output / n, n, b, s) for n in NAMES}
    (args.output / "results.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n"
    )
    print("条件                 権限差    分岐    公開成功    postA非成功    同時成立")
    for name, r in report.items():
        print(f"{name:18}", "     ".join("あり" if v else "なし" for v in r["answers"]))


if __name__ == "__main__":
    main()
