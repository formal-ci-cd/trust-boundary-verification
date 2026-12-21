"""End-to-end local reproduction from tracked generators, with no previous output tree."""

from pathlib import Path
import os, sys, subprocess, shutil, argparse, json

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v131"))
from score131 import PINS, emit, digest, require, read
from rerun131 import inputs, PINS as OLD

ACTION = "c872d6db8c6bf83a8eaa704fc93999f027d55dffbc63b8a6abdccb47df5f4cd4"


def compare(d):
    def old(n):
        return read(V / f"v{n}/summary.json")

    def new(n):
        return read(d / f"stage{n}/summary.json")

    checks = {}
    for mode in OLD:
        want = old(131)[mode]
        got = new(131)[mode]
        checks[mode + "_typed"] = all(
            got[k] == want[k]
            for k in (
                "primary",
                "plan",
                "subgroups",
                "paired",
                "unique_uploads",
                "differences",
                "executed",
            )
        )
        checks[mode + "_history"] = new(135)[mode]["counts"] == old(135)[mode]["counts"]
        checks[mode + "_cases"] = new(117)[mode] == old(117)[mode]
        checks[mode + "_reference"] = (
            digest(d / "stage119" / (mode + ".json")) == old(119)[mode]["local"]
        )
    checks["original_audit"] = new(117)["original"] == old(117)["original"]
    checks["negative_controls"] = new(134)["tampering"] == old(134)["tampering"]
    checks["witness_counts"] = new(134)["total"] == old(134)["total"]
    return dict(
        passed=all(checks.values()),
        checks=checks,
        traces_identical=new(134)["rows"] == old(134)["rows"],
        summaries={
            str(n): digest(d / f"stage{n}/summary.json") for n in (117, 131, 134, 135)
        },
    )


def run(a):
    d = a.output.resolve()
    b = a.binary.resolve()
    require(digest(b) == a.pin, "compiler")
    require(
        digest(Path(shutil.which("NuSMV"))) == read(V / "v76/summary.json")["solver"],
        "NuSMV",
    )
    lint = (
        Path("/src/actionlint")
        if Path("/src/actionlint").is_file()
        else Path(shutil.which("actionlint"))
    )
    require(digest(lint) == ACTION, "actionlint")
    require(1 <= a.workers <= 32, "workers")
    d.mkdir()

    def task(py, *args):
        require(digest(b) == a.pin, "compiler")
        print(
            "running",
            py,
            " ".join(str(z) for z in args if not isinstance(z, Path)),
            flush=True,
        )
        subprocess.run(
            [sys.executable, "-B", V / py, *args],
            check=True,
            env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
        )

    for n in (118, 131, 134, 135):
        (d / f"stage{n}").mkdir()
    task("v117/demo.py", b, "--out", d / "examples")
    task("v117/audit.py", d / "stage117")
    for mode, pin in OLD.items():
        _, plan = inputs(d / "stage117", mode)
        target = d / "stage118" / (mode + ".json")
        emit(target, plan)
        require(digest(target) == pin, mode)
    task("v119/reference.py", d / "stage117", d / "stage119")
    for mode, pin in PINS.items():
        base = [
            b,
            d,
            d / "stage131",
            mode,
            "--build-pin",
            a.pin,
            "--workers",
            str(a.workers),
        ]
        task("v131/rerun131.py", *base, "--freeze")
        for audit in ([], ["--audit"]):
            task("v131/rerun131.py", *base, "--pin", pin, *audit)
    task("v131/score131.py", d, a.pin)
    task("v134/traces134.py", d, d / "stage134")
    for mode in PINS:
        for audit in ([], ["--audit"]):
            task(
                "v135/proof135.py",
                b,
                d,
                d / "stage135",
                mode,
                "--build-pin",
                a.pin,
                "--workers",
                str(a.workers),
                *audit,
            )
    task("v135/score135.py", d, "--local")
    report = dict(binary=a.pin, workers=a.workers, **compare(d))
    emit(d / "replication.json", report)
    print(json.dumps(report), flush=True)
    require(report["passed"], "replication")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--pin", required=True)
    p.add_argument("--workers", type=int, default=8)
    run(p.parse_args())
