"""Controlled standard output from a stand-in solver, without launching NuSMV."""

import json
import subprocess
import sys
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v446"))
from controls446 import CTL, FINISH, FINITE, HEADER, MOCK, SET, STATE, TOTAL, TRACE

MODES = {
    "default": [],
    "ag": ["--ag-only"],
    "answers": ["--answers-only"],
    "tables": ["--large-bdd-tables"],
}
TRUE = "-- specification AG !x  is true"


def panel():
    for mode, flags in MODES.items():
        for label, extra in {
            "clean": "",
            "header": HEADER,
            "description": "Trace Description: CTL Counterexample",
            "type": "Trace Type: Counterexample",
            "loop": "-- Loop starts here",
            "state": STATE,
            "input": " -> Input: 2.2 <-",
            "full": TRACE,
            "orphan": "",
            "probe": "",
            "finite": "",
            "delayed": "",
        }.items():
            body = [TOTAL]
            if label == "orphan":
                body.append(STATE)
            body.append(CTL)
            if label == "probe":
                body.append(STATE)
            body.extend([TRUE, extra, FINITE])
            if label == "finite":
                body.append(STATE)
            if label == "delayed":
                body = [TOTAL, CTL, FINITE, TRUE, "", TRACE]
            if mode == "tables":
                body = [SET, *body, SET, FINISH]
            expected = label == "clean" or (
                label in ("probe", "finite") and mode != "answers"
            )
            yield mode + "-" + label, flags, "\n".join(body) + "\n", expected


def run(b, root):
    root = root.resolve()
    script = root / "NuSMV"
    script.write_text("#!" + sys.executable + "\n" + MOCK)
    script.chmod(0o700)
    rows = {}
    for k, flags, txt, expected in panel():
        d = root / k
        d.mkdir()
        (d / "case.smv").write_text(
            "MODULE main\nVAR x:boolean;\nASSIGN init(x) := FALSE; next(x) := x;\nCTLSPEC NAME q := AG !x;\n"
        )
        (d / "case.smv.map.json").write_text(
            json.dumps(
                {
                    "variables": {"x": {"kind": "VAR", "domain": "boolean"}},
                    "properties": {"q": "AG !x"},
                    "ir": {"diagnostics": []},
                }
            )
        )
        (d / "response.txt").write_text(txt)
        obs = subprocess.run(
            [
                str(b),
                "verify",
                "case.smv",
                "--property",
                "q",
                "--timeout",
                "8",
                "--log",
                "verify.log",
                *flags,
            ],
            check=False,
            cwd=d,
            env={
                "PATH": str(root),
                "TMPDIR": str(d),
                "CONTROL446": str(d),
                "CASE446": "static",
            },
            capture_output=True,
            timeout=12,
        )
        report = json.loads(obs.stdout)
        if (
            not (d / "called.json").exists()
            or report["witnesses"]
            or report["initial_states_nonempty"] is not True
            or report["ctl_initial_states_nonempty"] is not True
        ):
            raise ValueError(k)
        status = report["status"]
        if status not in ("completed-within-finite-model", "verification-failed") or (
            obs.returncode == 0
        ) != status.startswith("completed-"):
            raise ValueError((k, status))
        rows[k] = [expected, status]
    with (root / "results.json").open("x") as out:
        json.dump(rows, out, indent=2, sort_keys=True)
    return rows


def diffs(rows):
    if {n: x[0] for n, x in rows.items()} != {k: e for k, _, _, e in panel()}:
        raise ValueError("keys")
    return [
        n
        for n, (e, status) in rows.items()
        if status != ("completed-within-finite-model" if e else "verification-failed")
    ]


if __name__ == "__main__":
    if len(sys.argv) == 3:
        print(diffs(run(Path(sys.argv[1]).resolve(), Path(sys.argv[2]))))
    else:
        pre, post = [
            json.loads((D / (k + ".json")).read_text()) for k in ("pre", "post")
        ]
        print(len(pre), len(diffs(pre)), len(post), len(diffs(post)))
        old = json.loads((D.parent / "v446/results.json").read_bytes())
        controls = json.loads((D / "controls.json").read_bytes())
        if (
            len(diffs(pre)) != 27
            or diffs(post)
            or controls["script"] != old["script"]
            or controls["rows"] != old["rows"]
            or len(controls["rows"]) != 65
        ):
            raise ValueError("controls")
