"""Recount anonymous same-run observations, or verify the local controlled exports."""

import re
import shutil
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

from inputs550 import TAGS, D, ensure, workflow

sys.path.insert(0, str(D.parent / "v531"))
from check531 import ands, atom, verify_probe
from observe531 import digest, encode, lines, read_file


def observe(p):
    run = read_file(p / "run.json")
    data = read_file(p / "artifacts.json")
    jobs = read_file(p / "jobs.json")
    file = ".github/workflows/selection.yml"
    head = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=p / "checkout", text=True
    ).strip()
    actual = subprocess.check_output(
        ["git", "show", f"HEAD:{file}"], cwd=p / "checkout"
    )
    ensure(
        actual == workflow()
        and run["head_sha"] == head
        and run["repository"]["private"]
        and run["path"] == file
        and run["event"] == "push"
        and run["head_branch"] == "observe-selection-550"
        and run["conclusion"] == "success"
        and run["run_attempt"] == 1,
        "run binding",
    )
    ensure(
        jobs["total_count"] == len(jobs["jobs"]) == 2
        and all(
            j["conclusion"] == "success" and j["run_id"] == run["id"]
            for j in jobs["jobs"]
        ),
        "jobs",
    )
    arts = {r["name"]: r for r in data["artifacts"]}
    ensure(
        data["total_count"]
        == len(arts)
        == len(data["artifacts"])
        == len({x["id"] for x in arts.values()})
        and set(arts) == set(TAGS),
        "inventory",
    )
    logs = {}
    with ZipFile(p / "logs.zip") as z:
        for job in jobs["jobs"]:
            counters = job["steps"][1:-1]
            ensure(
                len(counters) == {"store": 9, "read": 10}[job["name"]]
                and all(x["conclusion"] == "success" for x in counters),
                "steps",
            )
            for s in counters:
                ensure(s["name"] not in logs, "repeated step")
                logs[s["name"]] = lines(z, job["name"], s)
    ensure(
        "##[warning]No files were found" in logs["Save none"]
        and "Artifact ID" not in logs["Save none"],
        "empty",
    )
    records = {}
    for tag in TAGS:
        item = arts[tag]
        ensure(item["workflow_run"]["id"] == run["id"] and not item["expired"], "run")
        raw = p / f"item-{item['id']}.zip"
        sha = digest(raw.read_bytes())
        ensure(
            item["digest"] == "sha256:" + sha
            and raw.stat().st_size == item["size_in_bytes"],
            "digest",
        )
        ensure(
            re.findall(
                r"^Artifact (\w+)\.zip successfully finalized\. Artifact ID (\d+)$",
                logs["Save " + tag],
                re.MULTILINE,
            )
            == [(tag, str(item["id"]))],
            "issued",
        )
        ensure(
            "SHA256 digest of uploaded artifact zip is " + sha in logs["Save " + tag],
            "upload",
        )
        receiver = logs["Receive " + tag]
        ensure(
            re.findall(
                r"^- (\w+) \(ID: (\d+), Size: \d+, Expected Digest: (sha256:[a-f0-9]{64})",
                receiver,
                re.MULTILINE,
            )
            == [(tag, str(item["id"]), item["digest"])]
            and "SHA256 digest of downloaded artifact is " + sha in receiver,
            "selected",
        )
        with ZipFile(raw) as z:
            ensure(z.namelist() == ["d.txt"] and z.read("d.txt") == b"NOTE-D\n", "text")
        ensure(logs["Read " + tag].splitlines().count("NOTE-D") == 1, "read")
        records[tag] = {
            "file": "d.txt",
            "text": "NOTE-D\n",
            "source_id_matches": True,
            "zip_matches": True,
        }
    return {
        "workflow": digest(actual),
        "jobs": 2,
        "steps": len(logs),
        "empty": "warning",
        "items": records,
    }


def queries(m):
    ensure(
        [(j["id"], len(j["steps"])) for j in m["ir"]["jobs"]]
        == [("read", 10), ("store", 9)],
        "order",
    )
    objs = {x["name"]: x["id"] for x in m["objects"]}
    ensure(len(m["objects"]) == 6 and set(objs) == set(TAGS + ["none"]), "candidates")
    receipts = {r["object"]: r for r in m["object_receipts"]}
    ensure(
        len(m["object_receipts"]) == len(receipts) == 5
        and set(receipts) == {objs[n] for n in TAGS},
        "receipts",
    )
    ensure(
        len(m["members"]) == 5
        and {(r["object"], r["relative_path"]) for r in m["members"]}
        == {(objs[n], "d.txt") for n in TAGS},
        "members",
    )
    terminal = "(pc_j0 in {done,failed,skipped,cancelled} & pc_j1 in {done,failed,skipped,cancelled})"
    observed = ["pc_j0 = done", "pc_j1 = done", "!" + objs["none"]]
    observed.extend(
        f"{t}_j{j}_s{i} = {atom('success')}"
        for j, count in [(0, 10), (1, 9)]
        for i in range(count)
        for t in ["conclusion", "outcome"]
    )
    for i, n in enumerate(TAGS):
        r = receipts[objs[n]]
        dest = "/workspace/recv/" + n
        ensure((r["job"], r["step"], r["destination"]) == (0, 2 * i, dest), "target")
        x = "file_j0_" + atom(dest + "/d.txt")
        ensure(x + "_content" in m["variables"], "content")
        observed.extend(
            [
                objs[n],
                r["received"],
                x,
                x + "_shared",
                x + "_content = " + atom("NOTE-D\n"),
            ]
        )
    joint = ands(observed)
    return {
        "terminal": terminal,
        "joint": joint,
        "other": f"({terminal} & !{joint})",
        "excluded": objs["none"],
    }


def run(b, d):
    d.mkdir()
    for f in ("selection.yml", "settings.json"):
        shutil.copyfile(D / f, d / f)
    subprocess.run(
        [
            b,
            "compile",
            "selection.yml",
            "--scenario",
            "settings.json",
            "--output",
            "pair.smv",
        ],
        cwd=d,
        check=True,
        stdout=subprocess.DEVNULL,
    )
    m = read_file(d / "pair.smv.map.json")
    rec = verify_probe(
        d,
        b,
        "selection",
        m,
        (d / "pair.smv").read_bytes(),
        queries(m),
        read_file(d / "settings.json"),
        True,
        [(x["code"], x["message"]) for x in m["ir"]["diagnostics"]],
    )
    doc = {
        "result": rec,
        "compiler": digest(b.read_bytes()),
        "solver": digest(Path(shutil.which("NuSMV")).read_bytes()),
        "input": digest(workflow()),
        "observed": digest((D / "observed.json").read_bytes()),
    }
    (d / "results.json").write_bytes(encode(doc))


def check():
    d = read_file(D / "results.json")
    obs = read_file(D / "observed.json")
    row = d["result"]
    ensure(
        d["observed"] == digest((D / "observed.json").read_bytes())
        and d["input"] == obs["workflow"] == digest(workflow())
        and (D / "selection.yml").read_bytes() == workflow(),
        "binding",
    )
    ensure(
        row["settings"] == read_file(D / "settings.json")
        and d["compiler"] == read_file(D.parent / "v548/results.json")["compiler"],
        "version",
    )
    ensure(
        obs["jobs"] == 2
        and obs["steps"] == 19
        and obs["empty"] == "warning"
        and set(obs["items"]) == set(TAGS),
        "coverage",
    )
    for item in obs["items"].values():
        ensure(
            item
            == {
                "file": "d.txt",
                "text": "NOTE-D\n",
                "source_id_matches": True,
                "zip_matches": True,
            },
            "item",
        )
    expected = {"terminal": True, "joint": True, "other": False, "excluded": False}
    ensure(
        row["status"] == "completed-with-unknown-coverage"
        and row["positive"] == expected
        and all(type(v) is bool for v in row["positive"].values()),
        "observations",
    )
    ensure(
        row["verification"]
        == {
            "nonempty": True,
            "ctl_nonempty": True,
            "answers_only": True,
            "deadlock_free": True,
            "exit_code": 0,
            "invariants": {"AG !observed_" + n: not v for n, v in expected.items()},
        },
        "inversion",
    )
    print("1 push, 2 jobs, 5 matching ZIP selections, 1 empty control")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        check()
    elif sys.argv[1] == "--observe":
        sys.stdout.buffer.write(encode(observe(Path(sys.argv[2]))))
    else:
        run(*(Path(p).resolve() for p in sys.argv[1:]))
