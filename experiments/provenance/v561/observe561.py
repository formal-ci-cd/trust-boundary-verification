"""Extract measurements without importing Rust outputs, forecasts or any label table."""

import json
import re
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v531"))
from observe531 import digest, encode, lines, need, read_file


def unique(pattern, text):
    [v] = re.findall(pattern, text, re.MULTILINE)
    return v


def observe(w):
    senders = {}
    receivers = {}
    ids = set()
    repo = set()
    revision = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=w / "private", text=True
    ).strip()
    for tag in ("source", "reader"):
        hosted = subprocess.check_output(
            ["git", "show", revision + ":.github/workflows/inventory-" + tag + ".yml"],
            cwd=w / "private",
        )
        need(hosted == (D / (tag + ".yml")).read_bytes(), "version")
    for d in w.glob("[0-9]*"):
        r = read_file(d / "run.json")
        source = r["event"] == "workflow_dispatch"
        repo.add(r["repository"]["id"])
        need(
            r["repository"]["private"]
            and r["head_repository"]["id"] == r["repository"]["id"]
            and r["head_sha"] == revision
            and r["head_branch"] == "main"
            and str(r["id"]) == d.name
            and r["event"] in ["workflow_dispatch", "workflow_run"]
            and r["run_attempt"] == 1
            and r["conclusion"] == "success",
            "run",
        )
        need(
            r["path"]
            == ".github/workflows/inventory-"
            + ("source" if source else "reader")
            + ".yml",
            "identity",
        )
        manifest = read_file(d / "jobs.json")
        [job] = manifest["jobs"]
        need(
            manifest["total_count"] == 1
            and job["run_id"] == r["id"]
            and job["conclusion"] == "success"
            and job["name"] == ("send" if source else "collect"),
            "job",
        )
        steps = job["steps"]
        need(
            [t["name"] for t in steps]
            == [
                "Set up job",
                *(["Generate", "Store"] if source else ["Receive", "Read"]),
                "Complete job",
            ]
            and all(t["conclusion"] == "success" for t in steps),
            "steps",
        )
        with ZipFile(d / "logs.zip") as z:
            setup, x, y = [lines(z, job["name"], t) for t in steps[:3]]
        need(unique(r"^Contents: (\w+)$", setup) == "read", "contents")
        if source:
            listing = read_file(d / "listing.json")
            need(len(listing["artifacts"]) == listing["total_count"] <= 1, "listing")
            value = int(unique(r"^CONTROL ([0-7])$", x))
            inv = json.loads(unique(r"^INVENTORY (.+)$", x))
            files = []
            proof = None
            if listing["total_count"]:
                [a] = listing["artifacts"]
                h = digest((d / "item.zip").read_bytes())
                need(
                    a["name"] == "bundle"
                    and a["workflow_run"]["id"] == r["id"]
                    and not a["expired"]
                    and a["digest"] == "sha256:" + h
                    and a["id"] not in ids,
                    "archive",
                )
                ids.add(a["id"])
                need(
                    unique(
                        r"^Artifact bundle\.zip successfully finalized\. Artifact ID (\d+)$",
                        y,
                    )
                    == str(a["id"])
                    and unique(r"^SHA256 digest of uploaded artifact zip is (\w+)$", y)
                    == h,
                    "upload",
                )
                with ZipFile(d / "item.zip") as z:
                    files = sorted(z.namelist())
                    need(
                        files
                        and len(set(files)) == len(files)
                        and all(z.read(f) == b"NOTE\n" for f in files),
                        "bytes",
                    )
                proof = (str(a["id"]), h)
            else:
                need(
                    "##[warning]No files were found with the provided path: out/. No artifacts will be uploaded."
                    in y
                    and "successfully finalized" not in y,
                    "empty",
                )
            senders[d.name] = (value, inv, proof, files)
        else:
            need(unique(r"^Actions: (\w+)$", setup) == "read", "actions")
            origin = unique(r"^ +run-id: (\d+)$", x)
            need(origin not in receivers, "unique sender")
            proof = None
            if "##[error]" in x:
                need(
                    unique(r"^##\[error\](.+)$", x)
                    == "Unable to download artifact(s): Artifact not found for name: bundle"
                    and "SHA256 digest of downloaded artifact" not in x,
                    "failed",
                )
            else:
                proof = unique(
                    r"^- bundle \(ID: (\d+), Size: \d+, Expected Digest: sha256:([a-f0-9]{64})\)$",
                    x,
                )
                need(
                    proof[1]
                    == unique(r"^SHA256 digest of downloaded artifact is (\w+)$", x),
                    "download",
                )
            if "##[error]" in y:
                need(
                    "cat: recv/a.txt: No such file or directory" in y
                    and unique(r"^##\[error\](.+)$", y)
                    == "Process completed with exit code 1."
                    and "NOTE" not in y.splitlines(),
                    "missing",
                )
                read = False
            else:
                need(y.splitlines().count("NOTE") == 1, "read")
                read = True
            receivers[origin] = (proof, read)
    need(
        len(repo) == 1
        and len(senders) == len(receivers) == 8
        and senders.keys() == receivers.keys(),
        "run links",
    )
    rows = []
    for run, (choice, inv, proof, files) in senders.items():
        downloaded, read = receivers[run]
        need(proof == downloaded, "same id and digest")
        rows.append(
            {
                "choice": choice,
                "inventory": inv,
                "zip": files,
                "receipt": downloaded is not None,
                "read": read,
            }
        )
    need(sorted(x["choice"] for x in rows) == list(range(8)), "complete domain")
    return sorted(rows, key=lambda x: x["choice"])


if __name__ == "__main__":
    sys.stdout.buffer.write(encode(observe(Path(sys.argv[1]))))
