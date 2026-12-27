"""Check tag identity and bounded Artifact feature profiles. Never import or run Action code."""

import hashlib
import json
import re
import sys
import tarfile
from collections import Counter
from pathlib import Path

D = Path(__file__).resolve().parent
A = D.parents[2] / "assets"
ALIASES = A / "official-compatibility.json"
VARIANTS = A / "artifact-variants-reviewed.json"
EVIDENCE = D / "evidence.json"
UP = "actions/upload-artifact"
DOWN = "actions/download-artifact"
PINS = {
    UP: ["4.6.2", "5.0.0", "6.0.0", "7.0.1"],
    DOWN: ["4.3.0", "5.0.0", "6.0.0", "7.0.0", "8.0.1"],
}
EXTRA = {
    UP: {
        "4.3.4": ["implicit-hidden-files", "absent-artifact-digest"],
        "4.4.0": ["absent-artifact-digest"],
        "4.4.3": ["absent-artifact-digest"],
    },
    DOWN: {"4.2.1": ["collection-nested"]},
}


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


def load(p):
    return json.loads(p.read_bytes())


def sha(data):
    return hashlib.sha256(data).hexdigest()


def tags(src, repo):
    lines = (src / f"{repo}.tags").read_text().splitlines()
    vals = {name.removeprefix("refs/tags/"): v for v, name in map(str.split, lines)}
    return {
        name: vals.get(name + "^{}", v)
        for name, v in vals.items()
        if not name.endswith("^{}")
    }


def variant(raw, ref, rev, features):
    repo, tag = ref.removeprefix("actions/").split("@")
    files = {}
    with tarfile.open(raw / (rev + ".tar.gz"), "r:gz") as src:
        for m in src:
            name = m.name.removeprefix(f"{repo}-{rev}/")
            if not re.fullmatch(
                "action[.]yml|package(-lock)?[.]json|dist/(upload/)?index[.]js|src/[a-zA-Z_0-9/-]+[.]ts",
                name,
            ):
                continue
            need(m.isfile() and m.size <= 16 * 1024 * 1024 and name not in files, name)
            files[name] = src.extractfile(m).read()
    meta = files["action.yml"]
    code = files[
        "dist/upload/index.js" if ref.startswith(UP + "@") else "dist/index.js"
    ]
    if repo == "upload-artifact":
        hidden = "implicit-hidden-files" in features
        need(
            (b"include-hidden-files:" not in meta) == hidden
            and (b"excludeHiddenFiles" not in code) == hidden,
            tag,
        )
        need(
            b"dot: true" in code
            and b"artifact-digest" not in meta
            and b"artifact-digest" not in code,
            tag,
        )
        need(
            all(
                b"core.setOutput('" + name + b"'" in code
                for name in (b"artifact-id", b"artifact-url")
            ),
            tag,
        )
        body = files["src/upload/upload-artifact.ts"]
        need(
            body.index(b"filesToUpload.length === 0")
            < body.index(b"await deleteArtifactIfExists(")
            < body.index(b"await uploadArtifact("),
            tag,
        )
    else:
        need(b"artifact-ids:" not in meta and b"digest-mismatch:" not in meta, tag)
        for text in (
            b"isSingleArtifactDownload || inputs.mergeMultiple",
            b"path.join(resolvedPath, artifact.name)",
            b"if (outcome.digestMismatch)",
            b"core.warning(",
        ):
            need(text in code and text in files["src/download-artifact.ts"], tag)
    locked = json.loads(files["package-lock.json"])["packages"]
    return {
        "revision": rev,
        "features": features,
        "hashes": {k: sha(v) for k, v in sorted(files.items())},
        "locked": {
            k: locked["node_modules/" + k]["version"]
            for k in [
                "@actions/artifact",
                "@actions/core",
                "@actions/glob",
                "minimatch",
            ]
            if "node_modules/" + k in locked
        },
    }


def extract(root, upstream, raw):
    sys.path.insert(0, str(D.parent / "v4"))
    from contracts import check

    refs = {}
    for action, versions in PINS.items():
        resolved = tags(root, action.split("/")[1])
        for version in versions:
            ref = action + "@v" + version
            rev = resolved["v" + version]
            entry = check(
                upstream,
                {"reference": ref, "revision": rev, "basis": action + "@" + rev},
            )
            need(not entry["add_revision"] and entry["basis_revision"] == rev, ref)
            refs[ref] = entry
        for version, features in EXTRA[action].items():
            rev = resolved["v" + version]
            ref = action + "@v" + version
            refs[ref] = variant(raw, ref, rev, features)
    return refs


def audit():
    refs = load(EVIDENCE)
    expected = set()
    by_tag = {r["reference"]: r for r in load(ALIASES)}
    original = load(A / "action-references.json")["references"]
    profiles = []
    for action, versions in PINS.items():
        for v in versions:
            ref = action + "@v" + v
            row = refs[ref]
            expected.add(ref)
            need(
                by_tag[ref] == row
                and row["basis"] == action + "@" + row["revision"]
                and row["basis_revision"] == row["revision"]
                and not row["add_revision"],
                ref,
            )
            need(
                original[row["basis"]]["metadataSha256"] == row["metadata_sha256"], ref
            )
        for v, features in EXTRA[action].items():
            ref = action + "@v" + v
            expected.add(ref)
            row = refs[ref]
            need(
                features == row["features"]
                and re.fullmatch("[0-9a-f]{40}", row["revision"]),
                ref,
            )
            need(
                all(re.fullmatch("[0-9a-f]{64}", h) for h in row["hashes"].values()),
                ref,
            )
            profiles.append(
                {
                    "reference": ref,
                    "revision": row["revision"],
                    "features": features,
                    "metadata_sha256": row["hashes"]["action.yml"],
                }
            )
    need(refs.keys() == expected and profiles == load(VARIANTS), "catalog")
    used = set(original)
    for block in [load(ALIASES), load(A / "artifact-variants.json"), profiles]:
        for entry in block:
            name = entry["reference"]
            for k in [name] + (
                [name.split("@")[0] + "@" + entry["revision"]]
                if entry.get("add_revision", True)
                else []
            ):
                need(k not in used, k)
                used.add(k)
    print(
        "9 tags at registered commits, 4 distinct feature profiles by tag and full revision"
    )


def population():
    old = load(D.parent / "v538/roles.json")["operations"]
    need(
        sum(old.values()) == 88
        and sum(v for k, v in old.items() if k.startswith("Upload/Download/")) == 65,
        "prior",
    )
    need(
        load(D / "reference-only.json")["profiles"]
        == load(D / "reference-isolated.json")["profiles"],
        "isolation",
    )
    primary = None
    for label, total in (("isolated", 72), ("temp", 75), ("producer", 76)):
        result = load(D / f"reference-{label}.json")
        outcomes = Counter()
        original = Counter()
        need(re.fullmatch("[0-9a-f]{64}", result["compiler"]), "binary")
        if label == "temp":
            primary = result["compiler"]
        if label == "producer":
            need(result["compiler"] == primary, "path sensitivity")
        for key, count in result["profiles"].items():
            a, b, c, d = key.split("/")
            need(
                type(count) is int
                and count > 0
                and (a != "ok" or c == "ok")
                and (b != "ok" or d == "ok"),
                key,
            )
            original[a, b] += count
            outcomes[c, d] += count
        if label == "isolated":
            baseline = original
        need(
            original == baseline
            and sum(outcomes.values()) == 88
            and original["ok", "ok"] == 65
            and outcomes["ok", "ok"] == total
            and outcomes["legacy", "legacy"] == 9,
            label,
        )
    print("88 generated pairs. Both roles 65 -> 72 -> 75, producer assumption 76.")


if __name__ == "__main__":
    audit()
    population()
    if len(sys.argv) > 1:
        need(extract(*map(Path, sys.argv[1:])) == load(EVIDENCE), "source digest")
