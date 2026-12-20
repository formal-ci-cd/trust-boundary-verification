"""Three tiny synthetic pairs, local NuSMV only. No shell from YAML is run."""

import argparse, sys, json, subprocess, tempfile
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v81"))
from cases81 import render, design
from experiment import require
from batch81 import PIN
from design import canonical, sha


def demo(b, d):
    data = dict(design())
    require(sha(canonical(data)) == PIN, "changed input")
    for key, expected in [
        ("g0274", [True, False, True]),
        ("g4882", [True, False, True]),
        ("g3346", [False, False, False]),
    ]:
        x = data[key]["options"]
        folder = d / key
        folder.mkdir()
        for name, v in render(x).items():
            (folder / name).write_bytes(v)
        result = []
        for position, name in enumerate(["all", "left", "right"]):
            out = name + ".smv"
            cmd = [
                b,
                "compile",
                "source.yml",
                "reader.yml",
                "--scenario",
                "settings.json",
                "--trace-run-pair",
                "0:1",
                "--output",
                out,
            ]
            if position:
                cmd += [
                    "--trace-lineage",
                    f"object_{position - 1}:sample.txt",
                    "--lineage-receipt",
                    f"2:{2 * position - 1}",
                ]
            subprocess.run(cmd, cwd=folder, stdout=subprocess.DEVNULL, check=True)
            primary = json.loads((folder / (out + ".map.json")).read_text())[
                "primary_property"
            ]
            require(
                primary
                == ("no_run_pair_selected" if position else "no_run_pair_placement"),
                "focus",
            )
            reply = subprocess.run(
                [
                    b,
                    "verify",
                    out,
                    "--safety-only",
                    "bdd",
                    "--timeout",
                    "45",
                    "--log",
                    name + ".log",
                ],
                cwd=folder,
                check=True,
                capture_output=True,
                text=True,
            )
            answer = json.loads(reply.stdout)
            require(
                answer["property"] == primary
                and answer["status"] == "completed-safety-only"
                and answer["initial_states_nonempty"]
                and answer["reachability"] in ("reachable", "unreachable"),
                "solver",
            )
            result.append(answer["reachability"] == "reachable")
        require(result == expected, "demo result")
        print(
            key,
            x["medium"],
            x["origin"],
            *(("到達" if r else "不達") for r in result),
            flush=True,
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    print("試験 媒体 起点 いずれか 第1保存物 第2保存物")
    if a.out:
        a.out.mkdir()
        demo(a.binary.resolve(), a.out)
    else:
        with tempfile.TemporaryDirectory() as t:
            demo(a.binary.resolve(), Path(t))
