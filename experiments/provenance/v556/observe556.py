"""Normalize two controlled private exports. Only public fixture facts leave the verifier."""

import re
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v531"))
from observe531 import digest, encode, lines, need, read_file


def observe(base):
    repo = base / "private"
    git = lambda *args: subprocess.check_output(["git", *args], cwd=repo)
    need(
        git("diff", "--name-only", "HEAD~1", "HEAD") == b"choice.txt\n", "isolate input"
    )
    seen = set()
    runs = set()
    rows = []
    for ref, choice, expected in (("HEAD~1", "a", "ALPHA"), ("HEAD", "b", "BETA")):
        p = base / choice
        raw = read_file(p / "run.json")
        filename = ".github/workflows/generation.yml"
        need(
            git("show", ref + ":" + filename) == (D / "generation.yml").read_bytes()
            and git("show", ref + ":choice.txt") == f"{choice}\n".encode(),
            "bindings",
        )
        need(
            raw["head_sha"] == git("rev-parse", ref).decode().strip()
            and raw["path"] == filename
            and raw["head_branch"] == "observe-generation-556"
            and raw["event"] == "push"
            and raw["run_attempt"] == 1
            and raw["conclusion"] == "success"
            and raw["repository"]["private"],
            "run",
        )
        runs.add(raw["id"])
        manifest = read_file(p / "jobs.json")
        need(
            manifest["total_count"] == len(manifest["jobs"]) == 2
            and {j["name"] for j in manifest["jobs"]} == {"build", "consume"},
            "jobs",
        )
        with ZipFile(p / "logs.zip") as z:
            logs = {}
            for job in manifest["jobs"]:
                need(
                    job["run_id"] == raw["id"] and job["conclusion"] == "success", "job"
                )
                for step in job["steps"]:
                    need(step["conclusion"] == "success", "conclusion")
                    if step["name"] in (
                        "Store",
                        "Receive",
                        "Generate text",
                        "Read A",
                        "Read B",
                    ):
                        need(step["name"] not in logs, "duplicate")
                        logs[step["name"]] = lines(z, job["name"], step)
        listing = read_file(p / "artifacts.json")
        [item] = listing["artifacts"]
        seen.add(item["id"])
        h = digest((p / "item.zip").read_bytes())
        need(
            item["name"] == "notes"
            and listing["total_count"] == 1
            and item["workflow_run"]["id"] == raw["id"]
            and not item["expired"]
            and item["digest"] == "sha256:" + h,
            "zip",
        )
        need(
            re.findall(
                r"^Artifact notes\.zip successfully finalized\. Artifact ID (\d+)$",
                logs["Store"],
                re.MULTILINE,
            )
            == [str(item["id"])]
            and "SHA256 digest of uploaded artifact zip is " + h in logs["Store"],
            "store",
        )
        need(
            re.findall(
                r"^- notes \(ID: (\d+), Size: \d+, Expected Digest: (sha256:[a-f0-9]{64})",
                logs["Receive"],
                re.MULTILINE,
            )
            == [(str(item["id"]), item["digest"])]
            and "SHA256 digest of downloaded artifact is " + h in logs["Receive"],
            "restore",
        )
        expected_name = choice + ".txt"
        need(
            re.findall("^BEFORE (.+)$", logs["Generate text"], re.MULTILINE)
            == [str([expected_name])],
            "pre-upload",
        )
        with ZipFile(p / "item.zip") as z:
            need(
                z.namelist() == [expected_name]
                and z.read(expected_name) == (expected + "\n").encode(),
                "payload",
            )
        outcomes = {}
        for name in ["a", "b"]:
            text = logs["Read " + name.upper()].splitlines()
            errors = [s for s in text if s.startswith("##[error]")]
            if name == choice:
                need(text.count(expected) == 1 and not errors, "marker")
            else:
                need(
                    f"cat: recv/{name}.txt: No such file or directory" in text
                    and errors == ["##[error]Process completed with exit code 1."],
                    "missing",
                )
            outcomes[name] = "failure" if errors else "success"
        rows.append(
            {
                "choice": choice,
                "before": [expected_name],
                "zip": [expected_name],
                "read": outcomes,
                "text": expected,
                "both_jobs_success": True,
                "matched_id_and_digest": True,
            }
        )
    need(len(seen) == len(runs) == 2, "distinct")
    return {"yaml": digest((D / "generation.yml").read_bytes()), "rows": rows}


if __name__ == "__main__":
    sys.stdout.buffer.write(encode(observe(Path(sys.argv[1]))))
