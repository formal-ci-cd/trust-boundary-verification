"""Pinned synthetic inputs only. Preserve unexpected responses, including missing answers."""

import argparse
import json
import re
import shutil
import subprocess
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fixtures156 import cases, digest, dump, need, plan

PIN = "9f82fa2cab7e81da86bc539841315a5b5c113784d67dd2fe349a56a1e240ce20"
STAGES = [
    "pr_placement_context",
    "pr_object_available",
    "pr_object_restored",
    "pr_object_restored_contents_write",
]


def invoke(cmd, dest, stem):
    start = time.monotonic()
    with (dest / (stem + ".out")).open("xb") as out:
        try:
            code = subprocess.run(
                cmd,
                cwd=dest,
                timeout=75,
                check=False,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=subprocess.STDOUT,
            ).returncode
        except subprocess.TimeoutExpired:
            code = "timeout"
    return code, round(time.monotonic() - start, 6)


def probes(artifact):
    formulas = {"seen": "transfer", "created": "object_0"}
    if artifact:
        formulas.update(
            {
                "all_saved": "pr_placement_context & (object_0 | object_1)",
                "wrong_source": "pr_object_restored & !object_1",
                "write_without_transfer": "pr_object_restored_contents_write & !pr_object_restored",
                "wrong_origin": "pr_object_restored & !pr_placement_context",
                "mix": "pr_object_restored & !object_1_untrusted",
                "target_without_broad": "pr_object_available & !all_saved",
                "different_saves": "all_saved & !pr_object_available",
            }
        )
    return formulas


def one(binary, d, case):
    key, files, _ = case
    artifact = key.startswith("A")
    dest = d / key
    dest.mkdir()
    for name, v in files.items():
        (dest / name).write_bytes(v)
    options = (
        ["--trace-run-pair", "0:1", "--trace-pr-placement", "objects"]
        if artifact
        else ["--trace-object-receipts"]
    )
    # Explicit writes and deletion are part of the fixture. Do not assume existence after removal.
    cmd = [
        binary,
        "compile",
        "source.yml",
        "reader.yml",
        "--scenario",
        "settings.json",
        *options,
        "--output",
        "pair.smv",
    ]
    rc, t = invoke(cmd, dest, "compile")
    result = {"compile": rc, "compile_s": t}
    if rc != 0:
        return result
    model = (dest / "pair.smv").read_bytes()
    result["smv"] = digest(model)
    m = json.loads((dest / "pair.smv.map.json").read_bytes())
    result["diagnostics"] = sorted({r["code"] for r in m["ir"]["diagnostics"]})
    if artifact:
        need([o["name"] for o in m["objects"]] == ["archive", "receipt"], "ordering")
        need({r["object"] for r in m["object_receipts"]} == {"object_1"}, "source")
    extra = probes(artifact)
    probe = (
        model.decode()
        + "\nDEFINE\n"
        + "".join(f"  {n} := {x};\n" for n, x in extra.items())
    )
    probe += "CTLSPEC FALSE;\n" + "".join(f"CTLSPEC AG !{n};\n" for n in extra)
    (dest / "audit.smv").write_text(probe)
    rc, t = invoke(["NuSMV", "-dynamic", "-ctt", "audit.smv"], dest, "ctl")
    result.update(ctl=rc, ctl_s=t)
    out = (dest / "ctl.out").read_text(errors="replace")
    if (
        rc != 0
        or "No deadlock state exists" not in out
        or not re.search(r"-- specification FALSE\s+is false", out)
        or re.search(r"\b(error|aborting|undefined|fatal)\b", out, re.IGNORECASE)
    ):
        result["invalid"] = True
        return result
    answers = {}
    for n in list(extra) + (STAGES if artifact else []):
        [v] = re.findall(
            r"^-- specification AG !" + n + r"\s+is (true|false)\s*$", out, re.MULTILINE
        )
        answers[n] = v == "false"
    result["answers"] = answers
    if artifact:
        rc, t = invoke(
            [
                binary,
                "verify",
                "pair.smv",
                "--safety-only",
                "bdd-stages",
                "--timeout",
                "60",
                "--log",
                "bdd.log",
            ],
            dest,
            "bdd",
        )
        result.update(bdd=rc, bdd_s=t)
        if rc == 0:
            parsed = json.loads((dest / "bdd.out").read_bytes())
            if (
                parsed["status"] == "completed-safety-only"
                and parsed["initial_states_nonempty"] is True
            ):
                result["fast"] = "".join(
                    {"reachable": "1", "unreachable": "0", "unknown": "?"}[
                        parsed["pr_stages"][n]
                    ]
                    for n in STAGES
                )
    return result


def main(a):
    labels = json.loads(a.labels.read_bytes())
    need(digest(a.labels.read_bytes()) == PIN and plan() == labels, "manifest")
    binary = a.binary.resolve()
    items = list(cases())
    if a.smoke:
        items = [
            c
            for c in items
            if c[0] in ("A11000011", "A11100011", "C000", "C100", "C200")
        ]
    a.dest.mkdir()
    with ThreadPoolExecutor(a.workers) as pool:
        rows = dict(
            zip(
                (c[0] for c in items),
                pool.map(lambda c: one(binary, a.dest, c), items),
                strict=True,
            )
        )
    dump(a.dest / "rows.json", rows)
    dump(
        a.dest / "run.json",
        {
            "binary": digest(binary.read_bytes()),
            "solver": digest(Path(shutil.which("NuSMV")).read_bytes()),
            "labels": PIN,
            "rows": digest((a.dest / "rows.json").read_bytes()),
        },
    )
    print(
        Counter(
            (
                "A" if k.startswith("A") else "C",
                r["compile"],
                r.get("ctl"),
                "answers" in r,
            )
            for k, r in rows.items()
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for k in ("binary", "labels", "dest"):
        parser.add_argument(k, type=Path)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--workers", type=int, default=4)
    main(parser.parse_args())
