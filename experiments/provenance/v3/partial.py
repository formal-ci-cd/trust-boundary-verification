"""Separate structural trial for calls that have no pinned definition. No security scoring."""

import json
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

from cohort_v3 import bound_file, digest, load, reconstruct
from edge import first_edge, run


def trial(binary, old, root, dest, extra=False):
    dest.mkdir()
    rows = []
    for i, files, name, prior in reconstruct(old, root):
        if prior["extended"].get("reason") != "external-workflow":
            continue
        with tempfile.TemporaryDirectory() as tmp:
            wd = Path(tmp)
            for n, file in files.items():
                shutil.copyfile(file, wd / n)
            if extra and i == 388:
                additions = []
                for f in (root / "extra-calls" / str(i)).glob("*.y*ml"):
                    if f.name not in files:
                        additions.append(digest(f))
                        shutil.copyfile(f, wd / f.name)
                source = load(root / "extra-calls/sources.json")
                if len(additions) != 2 or sorted(additions) != sorted(r["sha256"] for r in source):
                    raise ValueError("follow-up drift")
            opts = [binary, "compile", "./" + name, "--output", "model.smv"]
            raw = subprocess.run(opts, cwd=wd, capture_output=True, preexec_fn=bound_file)
            if raw.returncode != 1 or "外部再利用workflow" not in raw.stderr.decode():
                raise ValueError("different baseline")
            attempt = subprocess.run(
                [*opts, "--external-call-control-only"],
                cwd=wd,
                capture_output=True,
                preexec_fn=bound_file,
            )
            if attempt.returncode:
                from structure import rejection

                rows.append(
                    dict(
                        id=i,
                        status="unrepresented",
                        reason=rejection(attempt.stderr.decode(errors="replace")),
                    )
                )
                continue
            data = load(wd / "model.smv.map.json")
            abstract = [j for j in data["ir"]["jobs"] if j.get("unresolved_call")]
            if (
                not abstract
                or data["analysis_mode"] != "external-call-control-only"
                or data["verdict"] != "unknown-coverage"
            ):
                raise ValueError("missing limitation")
            props = data["properties"]
            if (
                len(props) != int(len(abstract) > 1) + 3 * len(abstract)
                or len(set(props.values())) != len(props)
                or data["primary_property"] not in props
                or any(
                    not k.startswith(("no_external_call_completion", "no_call_j")) for k in props
                )
            ):
                raise ValueError("ordinary property in partial run")
            entry, _, _ = first_edge((wd / "model.smv").read_text())
            result, log = run(entry)
            (dest / f"{i}.log").write_bytes(log)
            rows.append(
                dict(
                    id=i,
                    status="partial",
                    abstract=len(abstract),
                    model=digest(wd / "model.smv"),
                    edge=result,
                )
            )
    if len(rows) != 15:
        raise ValueError("different denominator")
    (dest / "records.json").write_text(json.dumps(rows, indent=2))
    print(
        Counter(x["status"] for x in rows),
        Counter(x.get("reason", x.get("edge", {}).get("status")) for x in rows),
    )


if __name__ == "__main__":
    trial(*(Path(x).resolve() for x in sys.argv[1:5]), extra=sys.argv[5:] == ["--extra"])
