"""Check generated inert examples only. Optional OSS pass stops at flatten_hierarchy."""

import argparse
import json
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
PREV = HERE.parent / "v153"
sys.path.insert(0, str(PREV))
from controls import design, guards, require
from demo import build
from pairs import FLAGS, compile_pair, read, sha

OBJECTS = [
    "pr_placement_context",
    "pr_object_available",
    "pr_object_restored",
    "pr_object_restored_contents_write",
]
MEMBERS = [
    "pr_placement_context",
    "pr_member_available",
    "pr_placement",
    "pr_placement_contents_write",
]


def verify(b, d, symbols, fast):
    tag = "fast" if fast else "ctl"
    cmd = [b, "verify", "pair.smv", "--log", tag + ".log", "--timeout", "60"]
    cmd += ["--safety-only", "bdd-stages"] if fast else ["--dynamic-reordering"]
    proc = subprocess.run(cmd, cwd=d, check=False, capture_output=True, timeout=90)
    (d / (tag + ".json")).write_bytes(proc.stdout)
    (d / (tag + ".err")).write_bytes(proc.stderr)
    r = json.loads(proc.stdout)
    if (
        proc.returncode
        or r["exit_code"] != 0
        or r["initial_states_nonempty"] is not True
    ):
        return "????"
    if fast:
        require(
            set(r["pr_stages"]) == set(symbols)
            and r["status"] == "completed-safety-only",
            "stages",
        )
        return "".join(
            {"reachable": "1", "unreachable": "0", "unknown": "?"}[r["pr_stages"][s]]
            for s in symbols
        )
    if r.get("ctl_initial_states_nonempty") is not True or not r["status"].startswith(
        "completed-"
    ):
        return "????"
    require("No deadlock state exists" in (d / "ctl.log").read_text(), "totality")
    result = ""
    for s in symbols:
        [v] = [p["value"] for p in r["properties"] if p["expression"] == "AG !" + s]
        require(type(v) is bool, "answer")
        result += "0" if v else "1"
    return result


def unnamed():
    # Neither YAML mentions a child name. make is opaque, not executed.
    base = next(files for name, files, _, _ in design() if name == "keep")
    for tag, generate, receive, write, bits in [
        ("possible", "make build", True, True, "1111"),
        ("reader-read", "make build", True, False, "1110"),
        ("reader-skipped", "make build", False, True, "1100"),
        ("empty", "echo done", True, True, "1000"),
    ]:
        files = base.copy()
        files["source.yml"] = files["source.yml"].replace(
            b"mkdir -p container && echo 'amber' > container/sample.txt",
            generate.encode(),
        )
        if not receive:
            files["reader.yml"] = files["reader.yml"].replace(b"if: true", b"if: false")
        if not write:
            files["reader.yml"] = files["reader.yml"].replace(
                b"contents: write", b"contents: read"
            )
        require(all(b"sample.txt" not in v for v in files.values()), "named")
        yield tag, files, ["--trace-pr-placement", "stages"], bits


def check_trace(dest, model):
    [trace] = [
        w
        for w in read(dest / "ctl.json")["witnesses"]
        if w["property"] == "AG !pr_object_restored"
    ]
    values = [x["values"] for x in trace["states"]]
    require(
        trace["observed_conditions"]["run0.event"] == "pull_request"
        and trace["observed_conditions"]["run0.fork"] == "true",
        "origin",
    )
    [r] = model["object_receipts"]
    obj = r["object"]
    latch = model["run_pair"]["object_restorations"][r["received"]]
    found = next(i for i, v in enumerate(values) if v[latch] == "TRUE")
    stored = next(i for i, v in enumerate(values) if v[obj] == "TRUE")
    require(
        0 < stored < found
        and values[found - 1][obj] == "TRUE"
        and values[found - 1][obj + "_untrusted"] == "TRUE"
        and values[found][r["received"]] == "TRUE"
        and values[found][r["untrusted"]] == "TRUE",
        "same object",
    )
    return {"saved": stored + 1, "restored": found + 1}


def extra():
    _, files, opts, _ = next(design())
    files = files.copy()
    files["source.yml"] = files["source.yml"].replace(
        b"> container/sample.txt",
        b"> container/sample.txt && echo blue > container/sibling.txt && rm -f container/sample.txt",
    )
    yield "sibling", files, opts, "1111"
    # Secondary control after the four-command chain produced a shell-contract diagnostic.
    split = files.copy()
    split["source.yml"] = files["source.yml"].replace(
        b" && echo blue > container/sibling.txt && rm -f container/sample.txt",
        b"\n      - run: echo blue > container/sibling.txt\n      - run: rm -f container/sample.txt",
    )
    yield "sibling-split", split, opts, "1111"
    _, files, opts, _ = next(unnamed())
    yield "assumed", files, opts + ["--assume-upload-input"], "1111"


def synthetic(b, d):
    prior = read(PREV / "results.json")
    result = {}
    for kind, series in [
        ("controls", design),
        ("guards", guards),
        ("unnamed", unnamed),
        ("extra", extra),
    ]:
        rows = {}
        for name, files, opts, expected in series():
            no_name = kind == "unnamed" or name == "assumed"
            obj_options = ["--trace-pr-placement", "objects"]
            if "--assume-upload-input" in opts:
                obj_options.append("--assume-upload-input")
            row = {"expected": expected}
            for arm, flags, symbols in [
                ("member", opts, MEMBERS),
                ("object", obj_options, OBJECTS),
            ]:
                dest = d / kind / name / arm
                model = build(b, dest, files, False, flags)
                if isinstance(model, str):
                    require(
                        no_name and arm == "member" and model == "no-named-member",
                        name + model,
                    )
                    row[arm] = model
                    continue
                require(model["primary_property"] == "no_" + symbols[2], "primary")
                if arm == "member" and kind in prior:
                    old = prior[kind]["rows"][name]
                    require(
                        old["model"] == sha(dest / "pair.smv")
                        and old["expected"] == expected,
                        "member drift",
                    )
                elif arm == "object":
                    pair = model["run_pair"]
                    require(
                        set(pair["object_restorations"]) == set(pair["object_receipts"])
                        and pair["object_receipts"],
                        "history",
                    )
                    if no_name:
                        require(
                            not model["members"]
                            and pair["without_named_member"] == pair["object_receipts"],
                            "unexpected member",
                        )
                ctl = verify(b, dest, symbols, False)
                fast = verify(b, dest, symbols, True)
                row[arm] = {"ctl": ctl, "staged": fast, "model": sha(dest / "pair.smv")}
                wanted = (
                    "1000"
                    if name.startswith("sibling") and arm == "member"
                    else expected
                )
                row[arm]["expected"] = wanted
                opaque = any(
                    x["code"] == "shell-contract" for x in model["ir"]["diagnostics"]
                )
                row[arm]["opaque"] = opaque
                row[arm]["agrees"] = ctl == wanted
                require(ctl == fast and "?" not in ctl, "incomplete")
                if name == "sibling-split":
                    require(not opaque, "opaque split")
                # Preserve the mismatch on the original chain. Never grade it as a match.
                if ctl != wanted:
                    require(
                        name == "sibling"
                        and arm == "member"
                        and opaque
                        and ctl == "1111",
                        f"{name} {arm} {ctl} {fast} {wanted}",
                    )
                if arm == "object" and ctl[2] == "1":
                    row[arm]["witness"] = check_trace(dest, model)
            rows[name] = row
        result[kind] = rows
        print(
            kind,
            len(rows),
            Counter(v["object"]["ctl"] for v in rows.values()),
            flush=True,
        )
    return result


def applicability(b, d, previous):
    # Reuse v153 direct structural subset. No property checks on third-party inputs.
    published = read(PREV / "results.json")["assembly"]["groups"]
    out = {}
    for group, old in published.items():
        source = previous / "paired" / group
        index = read(source / "index.json")
        require(len(index) == old["pairs"], "pair count")
        counts = Counter()
        for i, r in enumerate(index):
            if not (r["pull_request"] and (r["artifact"] or r["cache"])):
                continue
            support = {
                p.name: (p, sha(p))
                for p in (source / str(i)).iterdir()
                if p.suffix in (".yml", ".yaml")
            }
            paths = []
            for h in [r["source"], r["reader"]]:
                [name] = [n for n, (_, v) in support.items() if v == h]
                paths.append(name)
            counts["pairs"] += 1
            for mode in ["stages", "objects"]:
                dst = d / group / (str(i) + "-" + mode)
                dst.parent.mkdir(exist_ok=True, parents=True)
                options = [
                    *FLAGS,
                    "--trace-run-pair",
                    "0:1",
                    "--trace-pr-placement",
                    mode,
                ]
                trial = compile_pair(b, dst, paths, support, options)
                status = trial["status"]
                if status == "rejected":
                    reason = (dst / "compile.log").read_text()
                    status = next(
                        (
                            code
                            for code in ["no-object-candidate", "no-named-member"]
                            if code in reason
                        ),
                        "other",
                    )
                if status == "flat":
                    m = read(dst / "model.smv.map.json")
                    require(
                        trial["runs"] == 2
                        and trial["members"] == 0
                        and mode == "objects"
                        and m["primary_property"] == "no_pr_object_restored"
                        and m["run_pair"]["object_restorations"]
                        and all(
                            m["properties"].get("no_" + v) == "AG !" + v
                            for v in OBJECTS
                        ),
                        "object map",
                    )
                counts[mode + "/" + status] += 1
        require(counts["pairs"] == old["pr_with_official_pair"], "selection")
        out[group] = counts
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--previous", type=Path)
    args = parser.parse_args()
    binary = args.binary.resolve()
    args.dest.mkdir()
    data = {
        "binary": sha(binary),
        "solver": sha(Path(shutil.which("NuSMV"))),
        "synthetic": synthetic(binary, args.dest),
    }
    if args.previous:
        data["translation_only"] = applicability(binary, args.dest, args.previous)
        print(data["translation_only"])
    (args.dest / "results.json").write_text(
        json.dumps(data, sort_keys=True, indent=2) + "\n"
    )
