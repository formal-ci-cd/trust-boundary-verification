"""Run the standalone BDD stage command on the small, stratified Mac sample."""

from pathlib import Path
import sys, shutil, argparse, subprocess, json, platform

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v110"), str(V / "v113")]
from portable import samples, read, emit, digest, require, build
from cli113 import one


def controls(d, b, f, audit):
    examples = {}
    for label in ("plain", "incomplete", "empty", "conflict"):
        p = d / label
        if not audit:
            p.mkdir()
        flags = (
            []
            if label == "plain"
            else ["--trace-pr-placement", "any" if label == "incomplete" else "stages"]
        )
        base = p / "model"
        m = build(b, base, f, audit, flags)
        require(isinstance(m, dict), "compile")
        source = (base / "pair.smv").read_text()
        if label == "empty":
            source += "\nINIT FALSE\n"
        if label == "conflict":
            source = source.replace("AG !pr_member_available;", "AG !pr_placement;")
        model = p / "control.smv"
        if not audit:
            model.write_text(source)
            (p / "control.smv.map.json").write_bytes(
                (base / "pair.smv.map.json").read_bytes()
            )
        require(
            model.read_text() == source
            and digest(p / "control.smv.map.json")
            == digest(base / "pair.smv.map.json"),
            "test input",
        )
        cmd = [
            str(b),
            "verify",
            "control.smv",
            "--safety-only",
            "bdd-stages",
            "--timeout",
            "30",
            "--log",
            "attempt.log",
        ]
        if not audit:
            v = subprocess.run(cmd, cwd=p, capture_output=True, text=True, timeout=55)
            emit(
                p / "reply.json",
                dict(args=cmd, exit=v.returncode, out=v.stdout, err=v.stderr),
            )
        result = read(p / "reply.json")
        require(result["args"] == cmd and result["exit"] != 0, "should not succeed")
        if label == "empty":
            x = json.loads(result["out"])
            require(
                x["status"] == "empty-initial-domain"
                and x["initial_states_nonempty"] is False
                and set(x["pr_stages"].values()) == {"unknown"},
                "empty",
            )
            examples[label] = "unknown"
        else:
            reason = "一致しません" if label == "conflict" else "bdd-stages"
            require(
                not (p / "attempt.log").exists()
                and not result["out"].strip()
                and reason in result["err"],
                "preflight",
            )
            examples[label] = "rejected"
    return examples


def main(a):
    b = a.binary.resolve()
    d = a.root
    if not a.audit:
        d.mkdir()
    expected = read(V / "v110/selected.json")
    require(
        digest(V / "v110/selected.json")
        == "f34fb97ed76ecc6bbc4a7f992ed21ee03f808e660afe818a6a1778c90bf4a9d5",
        "sample",
    )
    results = {}
    example = None
    for name, k, (f, args), spec in samples():
        if name == "base" and k.startswith("case") and spec["expected"][-1] == "reach":
            example = f
        p = d / k
        meta = build(b, p, f, a.audit, [*args, "--trace-pr-placement", "stages"])
        require(isinstance(meta, dict), "model")
        r = one(b, p, p / "bdd", expected[k], 120, a.audit)
        require(r["answer"] == expected[k]["full"], "compare")
        results[k] = r
    require(results.keys() == expected.keys() and example is not None, "all")
    extra = controls(d, b, example, a.audit)
    emit(d / "rows.json", results)
    out = dict(
        records=digest(d / "rows.json"),
        baseline=digest(V / "v110/selected.json"),
        cases=len(results),
        controls=extra,
        binary=digest(b),
        solver=digest(Path(shutil.which("NuSMV"))),
        host=platform.machine(),
    )
    emit(d / "summary.json", out)
    print(len(results), extra)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("root", type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
