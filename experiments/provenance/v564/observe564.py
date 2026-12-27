"""Read archived API responses and logs; do not import forecasts, case labels or model outputs."""

import re
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

from inputs564 import TAGS, digest, encode, gated, need, pair
from observe531 import lines, read_file


def one(pattern, text):
    [v] = re.findall(pattern, text, re.MULTILINE)
    return v


def collect(w):
    root = w / "records"
    pr = read_file(root / "pr.json")
    head = pr["head"]
    base = pr["base"]
    need(
        head["repo"]["fork"]
        and not base["repo"]["private"]
        and head["repo"]["id"] != base["repo"]["id"]
        and head["repo"]["owner"]["id"] != base["repo"]["owner"]["id"]
        and pr["user"]["id"] == head["repo"]["owner"]["id"],
        "cross-fork",
    )
    need(head["ref"] == "sample" and base["ref"] == "main", "branch")
    [change] = read_file(root / "changes.json")
    need(
        change["filename"] == "sample.txt"
        and change["status"] == "added"
        and change["changes"] == 1
        and pr["changed_files"] == 1,
        "isolated change",
    )

    def git(repo, *args):
        return subprocess.check_output(["git", *args], cwd=w / repo)

    need(
        git("fork", "diff", "--name-only", head["sha"] + "^", head["sha"])
        == b"sample.txt\n",
        "diff",
    )
    need(
        git("fork", "show", head["sha"] + ":sample.txt")
        == b"The only change in this trial is this fixed text line.\n",
        "control",
    )
    runs = set()
    seen = set()
    rows = {}
    need({p.name for p in root.iterdir() if p.is_dir()} == set(TAGS), "cohort")
    for tag in TAGS:
        d = root / tag
        raw = pair(tag)
        raw["reader.yml"] = gated(
            raw["reader.yml"], head["sha"], head["repo"]["full_name"]
        )
        prefix = ".github/workflows/" + tag + "-"
        need(
            git("fork", "show", head["sha"] + ":" + prefix + "source.yml")
            == raw["source.yml"],
            "source",
        )
        for n, y in raw.items():
            need(git("parent", "show", base["sha"] + ":" + prefix + n) == y, "base")
        artifacts = {}
        removed = []
        jobs = {}
        received = {}
        outputs = {}
        sender = None
        for part in ("source", "reader"):
            src = part == "source"
            run = read_file(d / (part + ".json"))
            commit = head if src else base
            need(
                run["repository"]["id"] == base["repo"]["id"]
                and run["head_repository"]["id"] == commit["repo"]["id"]
                and run["head_sha"] == commit["sha"]
                and run["head_branch"] == commit["ref"],
                "run binding",
            )
            need(
                run["id"] not in runs
                and run["path"] == prefix + part + ".yml"
                and run["event"] == ("pull_request" if src else "workflow_run")
                and run["run_attempt"] == 1
                and run["status"] == "completed",
                "event",
            )
            runs.add(run["id"])
            if src:
                sender = run["id"]
            manifest = read_file(d / (part + ".jobs.json"))
            [job] = manifest["jobs"]
            name = "send" if src else "collect"
            need(
                manifest["total_count"] == 1
                and job["name"] == name
                and job["run_id"] == run["id"]
                and job["conclusion"] == run["conclusion"],
                "job",
            )
            steps = job["steps"]
            info = jobs[name] = {"status": job["conclusion"], "steps": []}
            if not steps:
                need(not src and job["conclusion"] == "skipped", "no job")
                continue
            with ZipFile(d / (part + ".zip")) as z:
                need(
                    steps[0]["name"] == "Set up job"
                    and steps[-1]["name"] == "Complete job",
                    "brackets",
                )
                setup = lines(z, name, steps[0])
                info["contents"] = one(r"^Contents: (read|write)$", setup)
                if not src:
                    need(one(r"^Actions: (\w+)$", setup) == "read", "actions")
                for i, st in enumerate(steps[1:-1]):
                    text = lines(z, name, st)
                    label = st["name"]
                    conclusion = st["conclusion"]
                    need(
                        label in raw[part + ".yml"].decode()
                        and conclusion in ("success", "failure", "skipped"),
                        "step",
                    )
                    info["steps"].append({"label": label, "conclusion": conclusion})
                    if conclusion == "skipped":
                        continue
                    if src:
                        ids = re.findall(
                            r"^Artifact (\w+)\.zip successfully finalized\. Artifact ID (\d+)$",
                            text,
                            re.MULTILINE,
                        )
                        if ids:
                            [(art, uid)] = ids
                            need(
                                art in ("note", "post")
                                and uid not in seen
                                and conclusion == "success",
                                "fresh",
                            )
                            seen.add(uid)
                            h = one(
                                r"^SHA256 digest of uploaded artifact zip is ([a-f0-9]{64})$",
                                text,
                            )
                            artifacts[uid] = (art, h, "send@" + str(i))
                        elif label.startswith("Prepare "):
                            need(conclusion == "success", "prepare")
                        else:
                            kind = one(
                                r"^##\[(warning|error)\]No files were found with the provided path: .+ No artifacts will be uploaded\.$",
                                text,
                            )
                            need(
                                (kind == "warning") == (conclusion == "success"),
                                "empty status",
                            )
                        removed.extend(
                            re.findall(
                                r"^Artifact '[^']+' \(ID: (\d+)\) deleted$",
                                text,
                                re.MULTILINE,
                            )
                        )
                    elif label.startswith("Receive "):
                        need(one(r"^ +run-id: (\d+)$", text) == str(sender), "run link")
                        if conclusion == "failure":
                            need(
                                "Artifact not found for name:" in text
                                and "SHA256 digest of downloaded artifact" not in text,
                                "failed transfer",
                            )
                            continue
                        art, uid, h = one(
                            r"^- (\w+) \(ID: (\d+), Size: \d+, Expected Digest: sha256:([a-f0-9]{64})\)$",
                            text,
                        )
                        need(
                            art == label.split()[1]
                            and art not in received
                            and artifacts[uid][:2] == (art, h)
                            and uid not in removed
                            and one(
                                r"^SHA256 digest of downloaded artifact is (\w+)$", text
                            )
                            == h,
                            "receipt",
                        )
                        received[art] = artifacts[uid][2]
                    elif label.startswith("Observe "):
                        marker = one(r"^NOTE-[A-Z]$", text)
                        need(conclusion == "success", "marker")
                        if label != "Observe skipped":
                            outputs[label.split()[1]] = marker
                        else:
                            need(marker == "NOTE-S", "skipped")
                    else:
                        raise ValueError("unexpected action")
        listing = read_file(d / "listing.json")
        current = set()
        need(len(listing["artifacts"]) == listing["total_count"], "list")
        for item in listing["artifacts"]:
            uid = str(item["id"])
            art, h, _ = artifacts[uid]
            f = d / (art + ".zip")
            need(
                uid not in current
                and item["workflow_run"]["id"] == sender
                and not item["expired"]
                and item["name"] == art
                and item["digest"] == "sha256:" + h
                and digest(f.read_bytes()) == h,
                "zip",
            )
            current.add(uid)
            with ZipFile(f) as z:
                need(z.namelist() == ["note.txt"], "contents")
                if art in received:
                    need(
                        z.read("note.txt") == (outputs[art] + "\n").encode(),
                        "marker binding",
                    )
                else:
                    need(z.read("note.txt") in (b"NOTE-A\n", b"NOTE-B\n"), "constant")
        need(
            len(removed) == len(set(removed))
            and current.isdisjoint(removed)
            and current | set(removed) == artifacts.keys()
            and outputs.keys() == received.keys(),
            "accounting",
        )
        rows[tag] = {
            "jobs": jobs,
            "downloads": received,
            "markers": outputs,
            "remaining": sorted(artifacts[i][2] for i in current),
            "deleted": sorted(artifacts[i][2] for i in removed),
            "hosted": {k: digest(x) for k, x in raw.items()},
        }
    need(len(runs) == 24, "run count")
    return {
        "different_owners": True,
        "different_repositories": True,
        "one_pull_request": True,
        "runs": len(runs),
        "saved_ids": len(seen),
        "rows": rows,
    }


if __name__ == "__main__":
    sys.stdout.buffer.write(encode(collect(Path(sys.argv[1]))))
