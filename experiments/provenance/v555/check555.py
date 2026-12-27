"""Audit published report anchors. Never interpret or run third-party workflow source."""

import hashlib
import json
import re
import sys
import urllib.error
import urllib.request
from html import unescape
from pathlib import Path

D = Path(__file__).resolve().parent
PIN = "d0530420e197904c79ffd1c60ead259b54703541c3dc8f27917bf8f415f7ff38"


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def registry():
    body = (D.parents[1] / "public-cases/registry/cases.json").read_bytes()
    need(sha(body) == PIN, "registry changed")
    return {x["id"]: x for x in json.loads(body)["cases"] if x["channel"] == "Artifact"}


def excerpt(k, page):
    text = unescape(re.sub(r"<[^>]+>", "", page))
    if k == "rsshub":
        scope = page.split('<h4 id="impact">')[1].split('<h4 id="resources">')[0]
        need("/actions/runs/" in scope, "run anchor")
        record = unescape(re.sub(r"<[^>]+>", "", scope))
        scopes = dict(
            re.findall(
                r"^\s*(Actions|Contents|Metadata|PullRequests): (write|read)\s*$",
                record,
                re.MULTILINE,
            )
        )
        need(len(scopes) == 4, "grant excerpt")
        return {"type": "reported_job", "receiver": scopes}
    if k == "spire":
        origin, receiver = text.split("workflow_run:", 1)

        def fields(block):
            return dict(
                re.findall(
                    r"^\s*(contents|issues|pull-requests|actions): (read|write)\s*$",
                    block,
                    re.MULTILINE,
                )
            )

        need("pull_request_review:" in origin, "event excerpt")
        return {
            "type": "declaration_excerpt",
            "producer": fields(origin),
            "receiver": fields(receiver),
        }
    if k == "attest":
        roles = re.findall(
            r"\b(rebuild-dist|commit-dist)\.yml is the (?:un)?privileged (?:producer|consumer)\. It runs on (pull_request|workflow_run) with contents: (read|write)",
            text,
        )
        need(
            len(roles) == 2
            and roles[0][:2] == ("rebuild-dist", "pull_request")
            and roles[1][:2] == ("commit-dist", "workflow_run"),
            "role excerpt",
        )
        return {
            "type": "report_description",
            "producer": {"contents": roles[0][2]},
            "receiver": {"contents": roles[1][2]},
        }
    return {"type": "no_scope_adopted"}


def anchors(item, page):
    base = "https://github.com/" + item["project"]
    anchors = re.findall(
        'href="'
        + re.escape(base)
        + r"/blob/([0-9a-f]{40})/(\.github/workflows/[\w.-]+\.ya?ml)\b",
        page,
    )
    links = sorted(
        set(
            re.findall(
                'href="' + re.escape(base) + r"/actions/runs/(\d+)/job/(\d+)", page
            )
        )
    )
    if item["id"] == "quarkus":
        need(
            page.index('id="issue-1-')
            < page.index("/actions/runs/")
            < page.index('id="issue-2-'),
            "wrong issue",
        )
        need(
            "/actions/runs/" not in page.split('id="issue-2-', 1)[1],
            "recheck second issue",
        )
    refs = {}
    for entry in item.get("files", []):
        [revision] = {rev for rev, name in anchors if name == entry["path"]}
        refs[entry["path"]] = revision
    return refs, links


def read_data(folder):
    result = {}
    for k, item in registry().items():
        slug = k if k == "rust-gcc" else item["sources"][0].rstrip("/").split("/")[-1]
        page = (folder / (slug + ".html")).read_text()
        metadata = json.loads((folder / (k + "-bindings.json")).read_bytes())
        refs, links = anchors(item, page)
        files = metadata["records"]
        need(
            refs == {name: r["ref"] for name, r in files.items()}
            and all(v["status"] == 200 for v in files.values()),
            "source bindings",
        )
        need(len(links) == len(metadata["statuses"]), "job bindings")
        result[k] = {
            "excerpt": excerpt(k, page),
            "anchors_sha256": sha(json.dumps(links).encode()),
            "public_status": metadata["statuses"],
            "definitions": [
                {"revision": refs[f["path"]], "sha256": files[f["path"]]["sha256"]}
                for f in item.get("files", [])
            ],
        }
    return result


def summarize(doc):
    cases = registry()
    need(doc.keys() == cases.keys(), "population")
    counts = {}
    for k, item in cases.items():
        d = doc[k]
        need(
            set(d) == {"excerpt", "anchors_sha256", "public_status", "definitions"},
            "unexpected field",
        )
        expected = item.get("files", [])
        records = d["definitions"]
        need(len(expected) == len(records), "definition count")
        need(
            all(
                re.fullmatch("[a-f0-9]{40}", r["revision"])
                and re.fullmatch("[a-f0-9]{64}", r["sha256"])
                for r in records
            ),
            "digest",
        )
        need(len({r["revision"] for r in records}) <= 1, "mixed origin")
        counts[k] = [
            sum(
                f["before"] == r["sha256"]
                for f, r in zip(expected, records, strict=True)
            ),
            sum(r["revision"] == item["parent"] for r in records),
        ]
        links = d["public_status"]
        need(
            links == ([[404, 404, 404]] if k in ("rsshub", "quarkus") else []),
            "link status",
        )
        need(re.fullmatch("[0-9a-f]{64}", d["anchors_sha256"]), "anchor digest")
    need(
        counts
        == {
            "rsshub": [0, 0],
            "spire": [2, 0],
            "attest": [2, 2],
            "rust-gcc": [1, 0],
            "quarkus": [0, 0],
        },
        "version correspondence",
    )
    need(
        doc["rsshub"]["excerpt"]
        == {
            "type": "reported_job",
            "receiver": {
                "Contents": "write",
                "Actions": "write",
                "PullRequests": "write",
                "Metadata": "read",
            },
        },
        "job",
    )
    need(
        doc["spire"]["excerpt"]
        == {
            "type": "declaration_excerpt",
            "producer": {"contents": "read"},
            "receiver": {
                "contents": "read",
                "actions": "read",
                "issues": "write",
                "pull-requests": "write",
            },
        },
        "declared",
    )
    need(
        doc["attest"]["excerpt"]
        == {
            "type": "report_description",
            "producer": {"contents": "read"},
            "receiver": {"contents": "write"},
        },
        "reported",
    )
    for k in ("rust-gcc", "quarkus"):
        need(doc[k]["excerpt"] == {"type": "no_scope_adopted"}, "unreported")
    return "7 historical files / 5 byte matches / 2 same-commit matches / 2 scope pairs in reports / 0 joined runtime labels"


def request(url):
    try:
        with urllib.request.urlopen(url, timeout=20) as r:
            need(r.url == url, "redirect")
            body = r.read(5 * 1024**2)
            need(len(body) < 5 * 1024**2, "oversized body")
            return r.status, body
    except urllib.error.HTTPError as e:
        return e.code, b""


def refresh(out, fixed):
    out.mkdir(mode=0o700)
    for k, item in registry().items():
        url = item["sources"][0]
        status, body = request(url)
        need(status == 200, "report")
        refs, links = anchors(item, body.decode())
        need(
            sha(json.dumps(links).encode()) == fixed[k]["anchors_sha256"],
            "changed report anchors",
        )
        slug = k if k == "rust-gcc" else url.rstrip("/").split("/")[-1]
        (out / (slug + ".html")).write_bytes(body)
        project = item["project"]
        files = {}
        for f, record in zip(
            item.get("files", []), fixed[k]["definitions"], strict=True
        ):
            name = f["path"]
            rev = refs[name]
            need(rev == record["revision"], "changed citation")
            status, data = request(
                f"https://raw.githubusercontent.com/{project}/{rev}/{name}"
            )
            files[name] = {"status": status, "sha256": sha(data), "ref": rev}
        statuses = []
        for run, job in links:
            urls = [
                f"https://api.github.com/repos/{project}/actions/runs/{run}",
                f"https://api.github.com/repos/{project}/actions/jobs/{job}",
                f"https://github.com/{project}/actions/runs/{run}/job/{job}",
            ]
            statuses.append([request(u)[0] for u in urls])
        (out / (k + "-bindings.json")).write_text(
            json.dumps({"records": files, "statuses": statuses})
        )


if __name__ == "__main__":
    data = json.loads((D / "observations.json").read_bytes())
    print(summarize(data))
    if len(sys.argv) > 1:
        if sys.argv[1] == "--refresh":
            refresh(Path(sys.argv[2]), data)
        need(read_data(Path(sys.argv[-1])) == data, "different observations")
        print("Historical source anchors and permission excerpts matched")
