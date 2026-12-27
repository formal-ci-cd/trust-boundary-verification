"""Read private Actions exports locally. Never emit run IDs, repository names, log lines or tokens."""

import json
import re
import sys
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

from make531 import cases, files


def need(ok, label):
    if not ok:
        raise ValueError(label)


def encode(data):
    return (
        json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    ).encode()


def digest(data):
    return sha256(data).hexdigest()


def read_file(p):
    def unique(pairs):
        d = dict(pairs)
        need(len(d) == len(pairs), p.name)
        return d

    return json.loads(p.read_bytes(), object_pairs_hook=unique)


def slug(job):
    return {
        "build (chosen)": "build_chosen",
        "build (default)": "build_default",
        "check (required)": "check[0]",
        "check (soft, true)": "check[1]",
        "produce (first)": "produce[0]",
        "produce (second)": "produce[1]",
        "invoke / nested": "invoke__nested",
    }.get(job, job)


def lines(z, job, step):
    if step["conclusion"] == "skipped":
        return ""
    name = (
        job.replace("/", "_") + "/" + str(step["number"]) + "_" + step["name"] + ".txt"
    )
    need(z.namelist().count(name) == 1, name)
    return "\n".join(
        re.sub(r"^\S+Z ", "", ln)
        for ln in z.read(name).decode("utf-8-sig").splitlines()
    )


def report(root, tag, dispatch=False):
    a, b = [
        read_file(root / f"{prefix}-{tag}.json") for prefix in ("sender", "receiver")
    ]
    need(
        a["head_repository"]["id"]
        == b["head_repository"]["id"]
        == a["repository"]["id"]
        == b["repository"]["id"],
        tag,
    )
    need(a["repository"]["private"] and b["repository"]["private"], tag)
    need(b["event"] == "workflow_run" and b["head_branch"] == "main", tag)
    if dispatch:
        need(
            a["event"] == "workflow_dispatch"
            and a["head_branch"] == "main"
            and a["head_sha"] == b["head_sha"],
            tag,
        )
    else:
        need(a["event"] == "pull_request" and a["head_branch"] == "sample", tag)
        [pr] = a["pull_requests"]
        need(
            pr["base"]["sha"] == b["head_sha"]
            and pr["head"]["sha"] == a["head_sha"]
            and pr["head"]["repo"]["id"] == pr["base"]["repo"]["id"],
            tag,
        )
    for run, typ in ((a, "source"), (b, "reader")):
        need(
            run["run_attempt"] == 1
            and run["status"] == "completed"
            and run["path"] == f".github/workflows/{tag}-{typ}.yml",
            tag,
        )
    listing = read_file(root / f"sender-{tag}.artifacts.json")
    items = listing["artifacts"]
    need(
        len(items) == listing["total_count"]
        and all(x["workflow_run"]["id"] == a["id"] and not x["expired"] for x in items),
        tag,
    )
    live = {str(x["id"]): x for x in items}
    created = {}
    removed = []
    downloads = {}
    outputs = {}
    jobs = {}
    link = 0
    for prefix, run in (("sender", a), ("receiver", b)):
        manifest = read_file(root / f"{prefix}-{tag}.jobs.json")
        need(len(manifest["jobs"]) == manifest["total_count"] > 0, tag)
        for job in manifest["jobs"]:
            name = slug(job["name"])
            need(
                job["run_id"] == run["id"]
                and name not in jobs
                and re.fullmatch(r"[a-zA-Z0-9_\[\]]+", name),
                name,
            )
            row = jobs[name] = {"status": job["conclusion"], "steps": []}
            if row["status"] == "skipped":
                need(not job["steps"] and name == "collect", name)
                continue
            with ZipFile(root / f"{prefix}-{tag}.zip") as z:
                steps = job["steps"]
                need(
                    steps[0]["name"] == "Set up job"
                    and steps[-1]["name"] == "Complete job",
                    name,
                )
                [permission] = re.findall(
                    r"^Contents: (read|write)$",
                    lines(z, job["name"], steps[0]),
                    re.MULTILINE,
                )
                row["contents"] = permission
                for i, step in enumerate(steps[1:-1]):
                    label = step["name"]
                    text = lines(z, job["name"], step)
                    item = {"conclusion": step["conclusion"], "label": label}
                    need(step["conclusion"] in ("success", "failure", "skipped"), label)
                    errors = [x for x in text.splitlines() if "##[error]" in x]
                    if errors:
                        need(len(errors) == 1, label)
                        if "Conflict:" in errors[0]:
                            item["reason"] = "conflict"
                        elif "No files were found" in errors[0]:
                            item["reason"] = "no-input"
                        elif "Artifact not found for name:" in errors[0]:
                            item["reason"] = "no-match"
                        else:
                            raise ValueError(label)
                    if "##[warning]No files were found" in text:
                        item["warning"] = "no-input"
                    if prefix == "sender":
                        for art, uid in re.findall(
                            r"^Artifact ([-a-z]+)\.zip successfully finalized\. Artifact ID (\d+)$",
                            text,
                            re.MULTILINE,
                        ):
                            need(
                                uid not in created
                                and "stored" not in item
                                and step["conclusion"] == "success",
                                label,
                            )
                            created[uid] = (name + "@" + str(i), art)
                            item["stored"] = art
                        removed.extend(
                            re.findall(
                                r"^Artifact '[^']+' \(ID: (\d+)\) deleted$",
                                text,
                                re.MULTILINE,
                            )
                        )
                    elif label.startswith("Receive ") and text:
                        ids = re.findall(r"^\s*run-id: (\d+)$", text, re.MULTILINE)
                        need(ids == [str(a["id"])], "upstream run")
                        link += 1
                        if step["conclusion"] == "success":
                            [(art, uid, hashval)] = re.findall(
                                r"^- ([-a-z]+) \(ID: (\d+), Size: \d+, Expected Digest: (sha256:[0-9a-f]{64})",
                                text,
                                re.MULTILINE,
                            )
                            need(
                                art == label.split()[1]
                                and uid in live
                                and live[uid]["name"] == art == created[uid][1]
                                and live[uid]["digest"] == hashval
                                and art not in downloads,
                                tag,
                            )
                            downloads[art] = created[uid][0]
                        else:
                            need(item.get("reason") == "no-match", label)
                    elif label.startswith("Observe ") and text:
                        [marker] = re.findall(r"^NOTE-[A-Z]$", text, re.MULTILINE)
                        outputs[label.split()[1]] = marker
                    row["steps"].append(item)
    need(
        live.keys().isdisjoint(removed)
        and len(removed) == len(set(removed))
        and (set(live) | set(removed)) == created.keys(),
        tag,
    )
    need(
        set(outputs) == set(downloads) and (link > 0 or b["conclusion"] == "skipped"),
        tag,
    )
    return {
        "source": a["conclusion"],
        "receiver": b["conclusion"],
        "jobs": jobs,
        "remaining": sorted(created[x][0] for x in live),
        "deleted": sorted(created[x][0] for x in removed),
        "downloads": downloads,
        "markers": outputs,
        "linked_by_run_id": bool(link),
    }


def collect(root, local):
    pinned = files()
    need(
        all((local / name).read_bytes() == v for name, v in pinned.items()),
        "YAML differs",
    )
    results = {tag: report(root, tag) for tag, *_ in cases()}
    return {
        "definitions": {n: digest(v) for n, v in pinned.items()},
        "same_repository": True,
        "pairs": results,
    }


if __name__ == "__main__":
    live, checkout = map(Path, sys.argv[1:])
    sys.stdout.buffer.write(encode(collect(live, checkout)))
