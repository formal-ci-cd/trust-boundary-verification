"""Pin the source, independently record a harmless control and replay all six sites jointly."""

import re
import shutil
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / "v554"), str(V / "v531")]
from check531 import ands, atom
from check554 import verify
from observe531 import digest, encode, lines, need, read_file

TARGETS = {
    "literal": "a.txt",
    "above": "x/a.txt",
    "at": None,
    "below": None,
    "wider": None,
    "optin": ".folder/sub/x/a.txt",
}
SETTINGS = {
    "operation_outcome": True,
    "repository_default_write": False,
    "cache_inventory_complete": True,
    "disable_cancel_input": True,
}


def observe(w):
    r = read_file(w / "run.json")
    need(
        r["path"] == ".github/workflows/hidden.yml"
        and r["repository"]["private"]
        and r["head_branch"] == "observe-root-559"
        and r["event"] == "push"
        and r["run_attempt"] == 1
        and r["conclusion"] == "success",
        "run",
    )
    y = (D / "hidden.yml").read_bytes()
    need(
        subprocess.check_output(
            ["git", "show", r["head_sha"] + ":" + r["path"]], cwd=w / "private"
        )
        == y,
        "workflow",
    )
    [job] = read_file(w / "jobs.json")["jobs"]
    need(
        job["run_id"] == r["id"]
        and job["name"] == "prepare"
        and job["conclusion"] == "success"
        and all(t["conclusion"] == "success" for t in job["steps"]),
        "job",
    )
    need([t["name"] for t in job["steps"][1:-1]] == ["Prepare", *TARGETS], "steps")
    data = read_file(w / "artifacts.json")
    by_name = {item["name"]: item for item in data["artifacts"]}
    need(
        len(by_name)
        == len(data["artifacts"])
        == data["total_count"]
        == len({i["id"] for i in by_name.values()})
        and by_name.keys() <= TARGETS.keys(),
        "listing",
    )
    observed = {}
    with ZipFile(w / "logs.zip") as z:
        for t in job["steps"][2:-1]:
            n = t["name"]
            log = lines(z, "prepare", t)
            missing = "##[warning]No files were found with the provided path:" in log
            matched = re.findall(
                r"^Artifact (\w+)\.zip successfully finalized\. Artifact ID (\d+)$",
                log,
                re.MULTILINE,
            )
            need("##[error]" not in log and missing == (n not in by_name), "status")
            if missing:
                need(not matched and "No artifacts will be uploaded." in log, n)
                observed[n] = None
                continue
            a = by_name[n]
            h = digest((w / (n + ".zip")).read_bytes())
            need(
                a["workflow_run"]["id"] == r["id"]
                and a["digest"] == "sha256:" + h
                and matched == [(n, str(a["id"]))]
                and "SHA256 digest of uploaded artifact zip is " + h in log,
                "artifact",
            )
            with ZipFile(w / (n + ".zip")) as item:
                [path] = item.namelist()
                need(item.read(path) == b"note\n", n)
                observed[n] = path
    return {"yaml": digest(y), "observed": observed}


def spec():
    result = ["pc_j0 = done"]
    defs = {}
    q = {"FALSE": False}
    for i, (n, expected) in enumerate(TARGETS.items()):
        result.append(f"outcome_j0_s{i + 1} = " + atom("success"))
        result.append(("" if expected else "!") + f"object_{i}")
        if expected:
            result.append(f"object_{i}_member_" + atom(expected) + "_present")
        q[f"AG !object_{i}"] = not expected
    defs["matches_all"] = ands(result)
    q["AG !matches_all"] = False
    defs["finished"] = "pc_j0 in {done,failed,skipped,cancelled}"
    q["AG !(finished & !matches_all)"] = True
    extra = "\nDEFINE\n" + "".join(f"  {n} := {x};\n" for n, x in defs.items())
    extra += "".join(f"CTLSPEC NAME prop{i} := {x};\n" for i, x in enumerate(q))
    return extra.encode(), q


def run(b, path):
    path.mkdir()
    shutil.copyfile(D / "hidden.yml", path / "hidden.yml")
    (path / "settings.json").write_bytes(encode(SETTINGS))
    subprocess.run(
        [
            b,
            "compile",
            "hidden.yml",
            "--scenario",
            "settings.json",
            "--output",
            "model.smv",
        ],
        cwd=path,
        check=True,
    )
    m = read_file(path / "model.smv.map.json")
    need(
        [(o["name"], o["id"], o["step"]) for o in m["objects"]]
        == [(n, f"object_{i}", i + 1) for i, n in enumerate(TARGETS)],
        "ids",
    )
    members = [(r["object"], r["relative_path"]) for r in m["members"]]
    need(
        members == [(f"object_{i}", p) for i, p in enumerate(TARGETS.values()) if p],
        "member names",
    )
    raw = (path / "model.smv").read_bytes()
    extra, q = spec()
    solver = Path(shutil.which("NuSMV"))
    probe, answers = verify(solver, path, raw, extra, "check")
    need(answers == q, (answers, q))
    return {
        "smv": digest(raw),
        "probe": probe,
        "ctl": digest(extra),
        "answers": answers,
        "compiler": digest(b.read_bytes()),
        "solver": digest(solver.read_bytes()),
        "diagnostics": sorted({d["code"] for d in m["ir"]["diagnostics"]}),
        "settings": SETTINGS,
        "yaml": digest((D / "hidden.yml").read_bytes()),
    }


def check():
    actual = read_file(D / "model.json")
    obs = read_file(D / "observed.json")
    extra, q = spec()
    need(
        obs["observed"] == TARGETS
        and obs["yaml"] == actual["yaml"] == digest((D / "hidden.yml").read_bytes()),
        "source",
    )
    need(
        encode(actual["answers"]) == encode(q)
        and actual["ctl"] == digest(extra)
        and encode(actual["settings"]) == encode(SETTINGS),
        "proof",
    )
    return actual


if __name__ == "__main__":
    if len(sys.argv) == 2:
        sys.stdout.buffer.write(encode(observe(Path(sys.argv[1]))))
    elif len(sys.argv) == 3:
        p = Path(sys.argv[2]).resolve()
        result = run(Path(sys.argv[1]).resolve(), p)
        (p / "model.json").write_bytes(encode(result))
        if (D / "model.json").exists():
            need(
                encode(result)
                == encode(
                    {
                        **check(),
                        "compiler": result["compiler"],
                        "solver": result["solver"],
                    }
                ),
                "replay",
            )
    else:
        check()
        print(
            "v559: six upload decisions, three ZIP paths, joint terminal result and no contrary terminal"
        )
