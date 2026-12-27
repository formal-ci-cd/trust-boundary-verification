"""Post hoc, exact-reference Artifact registrations. No Action code execution."""

import json
import re
import sys
import tarfile
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path.insert(0, str(V / "v542"))
from audit542 import DOWN, UP, A, load, need, sha, tags

# Exact feature families already represented by the reviewed parser.
FAMILIES = {
    UP: {
        "4.0.0": None,
        "4.3.0": "4.3.4",
        "4.3.3": "4.3.4",
        "4.6.1": "ea165f8d65b6e75b540449e92b4886f43607fa02",
    },
    DOWN: {
        "4.0.0": None,
        "4.1.1": "65a9edc5881444af0b9093a5e628f2fe47ea3b2e",
        "4.1.6": "65a9edc5881444af0b9093a5e628f2fe47ea3b2e",
        "4.1.9": "65a9edc5881444af0b9093a5e628f2fe47ea3b2e",
        "8.0.0": "3e5f45b2cfb9172054b4087a40e8e0b5a5461e7c",
    },
}
TABLE = A / "artifact-variants-extended.json"


def basis(action, ref):
    if ref == "4.3.4":
        old = load(V / "v542/evidence.json")[UP + "@v" + ref]
        return old["features"], old["hashes"]
    r = load(A / "action-references.json")["references"][action + "@" + ref]
    return r["features"], {"action.yml": r["metadataSha256"], **r["sourceFiles"]}


def sources(repo, rev, folder):
    files = {}
    with tarfile.open(folder / (rev + ".tar.gz"), "r:gz") as src:
        for m in src:
            name = m.name.removeprefix(repo + "-" + rev + "/")
            if not re.fullmatch(
                "action[.]yml|package(-lock)?[.]json|dist/(upload/)?index[.]js|src/[a-zA-Z_0-9/-]+[.]ts",
                name,
            ):
                continue
            need(m.isfile() and m.size <= 16 * 1024 * 1024 and name not in files, name)
            files[name] = src.extractfile(m).read()
    return files


def extract(tag_root, upstream, folder):
    rows = {}
    for action, decisions in FAMILIES.items():
        repo = action.split("/")[1]
        tagged = tags(tag_root, repo)
        for version, prior in decisions.items():
            rev = tagged["v" + version]
            files = sources(repo, rev, folder)
            name = action + "@v" + version
            hashes = {k: sha(v) for k, v in sorted(files.items())}
            meta = files["action.yml"]
            code = files.get("dist/upload/index.js", files.get("dist/index.js"))
            need(code, name)
            if prior is None:
                if action == UP:
                    need(
                        b"  overwrite:" not in meta
                        and b"  artifact-url:" not in meta
                        and b"core.setOutput('artifact-id'" in code,
                        name,
                    )
                else:
                    need(
                        b"  pattern:" not in meta
                        and b"  merge-multiple:" not in meta
                        and b"No artifacts found for run" in code,
                        name,
                    )
            else:
                if prior != "4.3.4":
                    src = upstream / repo / prior
                    before = {
                        str(f.relative_to(src)): sha(f.read_bytes())
                        for f in sorted((src / "src").rglob("*.ts"))
                    }
                    need(
                        before.keys() == {n for n in files if n.startswith("src/")},
                        name,
                    )
                    need(
                        all(
                            hashes[n] == h
                            or (version == "4.1.1" and n == "src/download-artifact.ts")
                            for n, h in before.items()
                        ),
                        name,
                    )
                if action == UP:
                    need(
                        b"core.setOutput('artifact-id'" in code
                        and b"core.setOutput('artifact-url'" in code
                        and (b"artifact-digest" in code) == (version == "4.6.1")
                        and (b"excludeHiddenFiles" in code) == (version == "4.6.1"),
                        name,
                    )
                elif version == "8.0.0":
                    need(
                        b"artifacts.length === 1" in code
                        and b"digestMismatch" in code
                        and b"skipDecompress" in code,
                        name,
                    )
                else:
                    need(
                        b"path.join(resolvedPath, artifact.name)" in code
                        and b"isSingleArtifactDownload || inputs.mergeMultiple" in code
                        and b"artifact-ids" not in code,
                        name,
                    )
            deps = json.loads(files["package-lock.json"])["packages"]
            rows[name] = {
                "revision": rev,
                "hashes": hashes,
                "locked": {
                    k: deps["node_modules/" + k]["version"]
                    for k in [
                        "@actions/artifact",
                        "@actions/core",
                        "@actions/glob",
                        "minimatch",
                    ]
                    if "node_modules/" + k in deps
                },
            }
    return rows


def profiles(rows):
    result = []
    need(len(rows) == 9, "study population")
    for action, decisions in FAMILIES.items():
        for version, prior in decisions.items():
            name = action + "@v" + version
            row = rows[name]
            need(
                re.fullmatch("[0-9a-f]{40}", row["revision"])
                and all(
                    re.fullmatch("[0-9a-f]{64}", h) for h in row["hashes"].values()
                ),
                name,
            )
            if prior is None:
                continue
            features, expected = basis(action, prior)
            fields = {
                n for n in row["hashes"] if n.startswith("src/") or n == "action.yml"
            }
            need("action.yml" in fields and len(fields) > 1, name)
            for field in fields:
                if version == "4.1.1" and field == "src/download-artifact.ts":
                    # Two reviewed core.info sites differ from the v4.1.7 source.
                    need(
                        row["hashes"][field]
                        == "1f7a02d5bb09d22589abe77bdb80e5e85aa286cca3e72ce4c03c9aa5af301111",
                        name,
                    )
                    continue
                if field not in expected:
                    need(version == "4.6.1" and field.startswith("src/"), field)
                    continue
                need(row["hashes"][field] == expected[field], (name, field))
            result.append(
                {
                    "reference": name,
                    "revision": row["revision"],
                    "features": features,
                    "metadata_sha256": row["hashes"]["action.yml"],
                }
            )
    return result


def counts():
    row = load(D / "counts.json")
    old = load(V / "v549/sensitivity.json")
    baseline = old["evaluation"]["after"]
    need(
        row["inputs"] == old["inputs"]
        and re.fullmatch("[a-f0-9]{64}", row["compiler"]),
        "sample",
    )
    profile = row["profiles"]
    need(
        sum(profile.values()) == baseline["flat"] - baseline["both"] == 65,
        "denominator",
    )
    gains = legacy = 0
    for label, n in profile.items():
        a, b, c, d = label.split("/")
        need(type(n) is int and n > 0 and (a, b) != ("ok", "ok"), label)
        need((c, d) == tuple("ok" if v == "new" else v for v in [a, b]), label)
        gains += n * ((c, d) == ("ok", "ok"))
        legacy += n * ("legacy" in (a, b))
    need(
        gains == 7 and legacy == 47 and profile["new/new/ok/ok"] == 3, "classification"
    )
    print("65 incomplete pairs, 7 gains, 47 with a legacy side")


if __name__ == "__main__":
    counts()
    rows = load(D / "evidence.json")
    need(profiles(rows) == load(TABLE), "contract drift")
    if len(sys.argv) > 1:
        need(extract(*map(Path, sys.argv[1:])) == rows, "source drift")
    print("9 reviewed revisions, 7 registered profiles, 2 unsupported")
