"""Time the stages of one inert CTL example. Measurements are separate from the safety census."""

import argparse
import re
import shutil
import subprocess
import time
from pathlib import Path

from pairs import digest, read, require, write


def main(a):
    a.dest.mkdir()
    d = a.dest
    raw = (
        (a.pairs / "1111110/model.smv").read_text().split("\nCTLSPEC ")[0].rstrip("\n")
    )
    target = "l2_target & !upload_regular_j0_0"
    model = d / "question.smv"
    model.write_text(f"{raw}\nCTLSPEC NAME additional := AG !({target});\n")
    stages = [
        ("read", "read_model -i question.smv"),
        ("go", "go"),
        ("fsm", "check_fsm"),
        ("initial", 'check_ctlspec -p "FALSE"'),
        ("property", "check_ctlspec -P additional"),
    ]
    req = d / "commands"
    req.write_text(
        "".join(f"{cmd}\necho END_{k}_CHECK\n" for k, cmd in stages) + "quit\n"
    )
    started = time.monotonic()
    times = {}
    log = d / "result.log"
    with req.open("rb") as inp, log.open("xb") as out:
        proc = subprocess.Popen(
            ["timeout", "-k", "5s", "600s", "stdbuf", "-oL", "-eL", "NuSMV", "-int"],
            cwd=d,
            stdin=inp,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        for rawline in proc.stdout:
            out.write(rawline)
            marker = re.search(rb"END_(\w+)_CHECK\s*$", rawline)
            if marker:
                k = marker[1].decode()
                require(k not in times, "duplicate")
                times[k] = time.monotonic() - started
                print(k, times[k], flush=True)
        rc = proc.wait()
    text = log.read_text(errors="replace")
    require(
        not rc
        and list(times) == [k for k, _ in stages]
        and "The transition relation is total" in text,
        "run",
    )
    answers = re.findall(r"-- specification (.+?)\s+is (true|false)", text)
    require(
        len(answers) == 2
        and answers[0] == ("FALSE", "false")
        and answers[1][1] == "true"
        and "l2_target" in answers[1][0],
        "CTL",
    )
    steps = {}
    prev = 0
    for k in times:
        steps[k] = round(1000 * (times[k] - prev), 2)
        prev = times[k]
    small = {
        m: read(a.pairs / f"1111110/{m}/row.json")["elapsed_ms"]
        for m in ("sat", "backward")
    }
    write(
        d / "result.json",
        dict(
            solver=digest(Path(shutil.which("NuSMV"))),
            model=digest(model),
            commands=digest(req),
            log=digest(log),
            stages_ms=steps,
            answers=answers,
            safety_ms=small,
            safety_query_count=len(read(a.pairs / "1111110/sat/row.json")["terms"]),
        ),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("pairs", type=Path)
    p.add_argument("dest", type=Path)
    main(p.parse_args())
