"""Compare frozen transfer conditions with hosted YAML, with and without recorded event metadata."""

import shutil
import subprocess
import sys
from pathlib import Path

from inputs564 import TAGS, D, V, cfg, digest, encode, gated, need, pair

sys.path.insert(0, str(V / "v554"))
from check531 import queries
from check554 import verify
from observe531 import read_file

MODES = (
    "registered",
    "unknown",
    "observed",
    "wrong_commit",
    "other_origin",
    "delete_free",
)


def inputs(tag, mode, head, origin, base):
    raw = pair(tag)
    settings = cfg(mode != "delete_free")
    if mode != "registered":
        raw["reader.yml"] = gated(raw["reader.yml"], head, origin)
    if mode not in ("registered", "unknown"):
        settings.update(github_repository=base)
        settings["runs"][0].update(
            github_head_repository=origin
            if mode != "other_origin"
            else "other-owner/placeholder",
            github_head_sha=head
            if mode != "wrong_commit"
            else ("b" if head[0] == "a" else "a") + head[1:],
        )
    return {**raw, "settings.json": encode(settings)}


def test(raw, m, tag, obs, solver, d):
    check = queries(m, obs, tag)
    need(check.pop("fork_boundary") == "pr_artifact_boundary", "primary")
    defs = {"end_pair": check["terminal"], "matches_history": check["joint"]}
    props = {
        "init": "FALSE",
        "terminal": "AG !end_pair",
        "matching": "AG !matches_history",
        "other": "AG !(end_pair & !matches_history)",
    }
    for key, x in [
        ("r", "pr_object_restored"),
        ("b", "pr_artifact_boundary"),
        ("start", "pc_j1 != skipped"),
    ]:
        defs["bit_" + key] = x
        props[key] = "AG !(end_pair & bit_" + key + ")"
        props["no_" + key] = "AG !(end_pair & !bit_" + key + ")"
    props["original"] = "AG !pr_artifact_boundary"
    props["original_r"] = "AG !pr_object_restored"
    props["invalid"] = "AG !(pr_artifact_boundary & !pr_object_restored)"
    need(
        "CTLSPEC NAME no_pr_artifact_boundary := AG !pr_artifact_boundary;"
        in raw.decode(),
        "primary binding",
    )
    extra = (
        "DEFINE\n"
        + "".join(f" {k} := {x};\n" for k, x in defs.items())
        + "".join(f"CTLSPEC NAME trial_{k} := {x};\n" for k, x in props.items())
    )
    probe, a = verify(solver, d, raw, extra.encode(), "trace")
    need(set(a) == set(props.values()) and len(a) == len(props), tag)
    return {"probe": probe, "answers": {k: a[v] for k, v in props.items()}}


def run(b, out, live=None):
    out.mkdir()
    observed = read_file(D / "observed.json")["rows"]
    if live:
        pr = read_file(live / "records/pr.json")
        args = (
            pr["head"]["sha"],
            pr["head"]["repo"]["full_name"],
            pr["base"]["repo"]["full_name"],
        )
    else:
        args = ("a" * 40, "sample-owner/text", "sample-org/text")
    solver = Path(shutil.which("NuSMV"))
    rows = {}
    for mode in MODES:
        rows[mode] = {}
        for tag in TAGS:
            d = out / (tag + "-" + mode)
            d.mkdir()
            y = inputs(tag, mode, *args)
            for n, x in y.items():
                (d / n).write_bytes(x)
            if live and mode != "registered":
                need(
                    all(digest(y[n]) == h for n, h in observed[tag]["hosted"].items()),
                    "hosted bytes",
                )
            with (d / "compile.log").open("xb") as log:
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
                    stdout=log,
                    stderr=log,
                    check=True,
                )
            raw = (d / "pair.smv").read_bytes()
            m = read_file(d / "pair.smv.map.json")
            r = test(raw, m, tag, observed[tag], solver, d)
            r.update(
                inputs={k: digest(v) for k, v in y.items()},
                model=digest(raw),
                diagnostics=sorted({x["code"] for x in m["ir"]["diagnostics"]}),
            )
            rows[mode][tag] = r
        print(
            mode,
            [
                (k, v["answers"]["matching"], v["answers"]["other"])
                for k, v in rows[mode].items()
                if v["answers"]["matching"] or not v["answers"]["other"]
            ],
            flush=True,
        )
    result = {
        "compiler": digest(b.read_bytes()),
        "solver": digest(solver.read_bytes()),
        "exact": live is not None,
        "rows": rows,
    }
    (out / "records.json").write_bytes(encode(result))
    return result


if __name__ == "__main__":
    result = run(*(Path(x).resolve() for x in sys.argv[1:]))
    f = D / ("records.json" if result["exact"] else "portable.json")
    if f.exists():
        need(encode(result["rows"]) == encode(read_file(f)["rows"]), "replay")
