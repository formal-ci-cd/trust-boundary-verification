"""Run only the compiler and model checker on inert fixture pairs. No hosted jobs."""

import shutil
import subprocess
import sys
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path.insert(0, str(V / "v564"))
from trial564 import TAGS, digest, encode, inputs, need, read_file, verify

QUERIES = {
    "empty": "FALSE",
    "safe": "AG !pr_artifact_boundary",
    "no_end": "AG !finished",
    "no_event": "AG !(finished & pr_artifact_boundary)",
    "no_absence": "AG !(finished & !pr_artifact_boundary)",
    "can_end": "AG (EF finished)",
}
END = " & ".join(f"pc_j{j} in {{done,failed,skipped,cancelled}}" for j in range(2))
PROBE = (
    "DEFINE\n finished := "
    + END
    + ";\n"
    + "".join(f"CTLSPEC NAME ask_{k} := {expr};\n" for k, expr in QUERIES.items())
).encode()
# Keep the historical input spelling used in v564. "observed" means event metadata only.
ARMS = {
    "before": "unknown",
    "after": "unknown",
    "after_event": "observed",
    "after_free": "delete_free",
}


def replay(old, new, out, live=None):
    out.mkdir()
    solver = Path(shutil.which("NuSMV")).resolve()
    ctx = ("a" * 40, "sample-owner/text", "sample-org/text")
    if live:
        pr = read_file(live / "records/pr.json")
        ctx = (
            pr["head"]["sha"],
            pr["head"]["repo"]["full_name"],
            pr["base"]["repo"]["full_name"],
        )
    data = {
        "compiler": [digest(b.read_bytes()) for b in (old, new)],
        "solver": digest(solver.read_bytes()),
        "probe": digest(PROBE),
        "rows": {},
    }
    for arm, mode in ARMS.items():
        data["rows"][arm] = {}
        for tag in TAGS:
            work = out / (arm + "-" + tag)
            work.mkdir()
            files = inputs(tag, mode, *ctx)
            for name, raw in files.items():
                (work / name).write_bytes(raw)
            with (work / "compile.log").open("xb") as log:
                subprocess.run(
                    [
                        old if arm == "before" else new,
                        "compile",
                        "source.yml",
                        "reader.yml",
                        "--scenario",
                        "settings.json",
                        "--output",
                        "pair.smv",
                    ],
                    cwd=work,
                    stdout=log,
                    stderr=log,
                    check=True,
                )
            raw = (work / "pair.smv").read_bytes()
            need(
                b"CTLSPEC NAME no_pr_artifact_boundary := AG !pr_artifact_boundary;"
                in raw,
                "unbound B",
            )
            probe, ans = verify(solver, work, raw, PROBE, "score")
            need(set(ans) == set(QUERIES.values()), "queries")
            data["rows"][arm][tag] = {
                "inputs": {k: digest(x) for k, x in files.items()},
                "model": digest(raw),
                "probe": probe,
                "answers": {k: ans[v] for k, v in QUERIES.items()},
            }
    (out / "results.json").write_bytes(encode(data))
    if live:
        from observe564 import collect

        need(
            encode(collect(live)) == (V / "v564/observed.json").read_bytes(),
            "lab truth",
        )
    saved = D / ("hosted.json" if live else "portable.json")
    if saved.is_file():
        need(encode(data["rows"]) == encode(read_file(saved)["rows"]), "replay")
    print("48 models, 288 answers", "original" if live else "portable")


if __name__ == "__main__":
    replay(*(Path(x).resolve() for x in sys.argv[1:]))
