"""Compare frozen official sources without loading Action code or workflow inputs."""

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v4"))
from contracts import CAT, check, prior, read

UPLOAD = "actions/upload-artifact"
V435 = "89ef406dd8d7e03cfd12d9e0a4a378f454709029"
V4 = "ea165f8d65b6e75b540449e92b4886f43607fa02"
V700 = "bbbca2ddaa5d8feaa63e36b76fdaad77386f024f"
V7 = "cf430e030ddbb5b0abf93d22962f4752f3646cd9"
DOWNLOAD = "9000827ccba6bdab643e8b6fd33ac0654aef8333"
OLD = "97a0fba1372883ab732affbe8f94b823f91727db"
PINS = {"v4.3.5": V435, "v4": V4, "v7.0.0": V700, "v7": V7}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def inventory(d):
    paths = list((d / "src").rglob("*.ts")) + [
        d / "action.yml",
        d / "package.json",
        d / "package-lock.json",
    ]
    for s in (
        "merge/action.yml",
        "dist/index.js",
        "dist/upload/index.js",
        "dist/merge/index.js",
    ):
        if (d / s).is_file():
            paths.append(d / s)
    resolved = read(d / "package-lock.json")["packages"]
    return {
        "files": {str(f.relative_to(d)): sha(f) for f in paths},
        "versions": {
            k: resolved["node_modules/" + k]["version"]
            for k in (
                "@actions/artifact",
                "@actions/glob",
                "@actions/core",
                "minimatch",
            )
            if "node_modules/" + k in resolved
        },
    }


def merge(d):
    # Exactly the .js extension on relative imports is removed.
    paths = sorted(
        p for sub in ("merge", "shared") for p in (d / "src" / sub).rglob("*.ts")
    )
    return {
        str(p.relative_to(d)): re.sub(
            r"(?m)(from '\.\.?/[^']+?)\.js'$", r"\1'", p.read_text()
        )
        for p in paths
    }


def audit(src, tags):
    observed = {
        line.split()[1].removeprefix("refs/tags/"): line.split()[0]
        for line in tags.read_text().splitlines()
    }
    require(all(observed[tag] == sha for tag, sha in PINS.items()), "tag commit")
    ds = {sha: src / "upload-artifact" / sha for sha in [*PINS.values(), OLD]}
    snapshots = {sha: inventory(path) for sha, path in ds.items()}
    for rev in (V4, V700, V7):
        old = prior[f"{UPLOAD}@{rev}"]
        actual = snapshots[rev]["files"]
        require(
            all(actual[name] == val for name, val in old["sourceFiles"].items()),
            "previous sources",
        )
        require(actual["action.yml"] == old["metadataSha256"], "previous metadata")
    [v700] = [r for r in read(CAT) if r["reference"] == UPLOAD + "@v7.0.0"]
    require(
        v700 == check(src, v700) and v700["basis_revision"] == V700,
        "v7.0.0 compatibility",
    )
    require(
        len(merge(ds[V4])) == 7 and merge(ds[V4]) == merge(ds[V7]),
        "merge relative imports",
    )
    v4_merge = (ds[V4] / "merge/action.yml").read_bytes()
    require(
        v4_merge.replace(b"using: 'node20'", b"using: 'node24'")
        == (ds[V7] / "merge/action.yml").read_bytes(),
        "merge metadata",
    )
    require(read(ds[OLD] / "package.json")["version"] == "3.0.0", "old generation")
    old_meta = (ds[V435] / "action.yml").read_text()
    dist = (ds[V435] / "dist/upload/index.js").read_text()
    require(
        "include-hidden-files" not in old_meta and "artifact-digest" not in old_meta,
        "v4.3.5 metadata",
    )
    require(
        "excludeHiddenFiles" not in dist
        and "dot: true" in dist
        and "core.setOutput('artifact-digest'" not in dist,
        "v4.3.5 distribution",
    )
    require(
        "core.setOutput('artifact-id'" in dist
        and "core.setOutput('artifact-url'" in dist,
        "v4.3.5 outputs",
    )
    for sha_code in (V700, V7):
        lib = (ds[sha_code] / "dist/upload/index.js").read_text()
        require(
            "artifactFileName = external_path_.basename(files[0])" in lib
            and "name = artifactFileName" in lib,
            "raw single file",
        )
        upload = (ds[sha_code] / "src/upload/upload-artifact.ts").read_text()
        require(
            upload.index("filesToUpload.length > 1")
            < upload.index("await deleteArtifactIfExists(inputs.artifactName)")
            < upload.index("options.skipArchive = true"),
            "overwrite order",
        )
    folder = src / "download-artifact" / DOWNLOAD
    snapshots[DOWNLOAD] = inventory(folder)
    v8 = prior["actions/download-artifact@v8"]
    require(
        all(snapshots[DOWNLOAD]["files"][k] == v for k, v in v8["sourceFiles"].items()),
        "v8 files",
    )
    require(
        snapshots[DOWNLOAD]["files"]["action.yml"] == v8["metadataSha256"],
        "v8 metadata",
    )
    code = (folder / "dist/index.js").read_text()
    for term in [
        "const urlEndsWithZip = urlPath.endsWith('.zip');",
        "const isZip = mimeType === 'application/zip'",
        "if (isZip && !skipDecompress)",
        "response.message.headers['content-disposition']",
        "let fileName = 'artifact';",
        "fileName = external_path_.basename(decodeURIComponent(rawName.trim()))",
        "const filePath = external_path_.join(directory, fileName)",
    ]:
        require(term in code, term)
    catalog = Path("assets/artifact-variants.json")
    if catalog.exists():
        profiles = [
            (
                UPLOAD + "@v4.3.5",
                V435,
                "action.yml",
                ["implicit-hidden-files", "absent-artifact-digest"],
            ),
            (UPLOAD + "/merge@v4", V4, "merge/action.yml", ["merge-subaction"]),
        ]
        expected = [
            dict(
                reference=ref,
                revision=rev,
                features=features,
                metadata_sha256=snapshots[rev]["files"][meta],
            )
            for ref, rev, meta, features in profiles
        ]
        require(read(catalog) == expected, "variant catalog mismatch")
        registered = set(prior)
        for row in read(CAT):
            registered.add(row["reference"])
            if row["add_revision"]:
                registered.add(row["reference"].split("@")[0] + "@" + row["revision"])
        for ref, rev, _, _ in profiles:
            for k in (ref, ref.split("@")[0] + "@" + rev):
                require(k not in registered, "duplicate registration")
                registered.add(k)
    return {
        "tags": PINS,
        "snapshots": snapshots,
        "merge_subtree_identical_after_relative_js_normalization": True,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("refs", type=Path)
    p.add_argument("--record", type=Path)
    a = p.parse_args()
    checked = audit(a.root, a.refs)
    if a.record:
        with a.record.open("x") as f:
            json.dump(checked, f, sort_keys=True, indent=2)
            f.write("\n")
    else:
        require(checked == read(HERE / "official-sources.json"), "pinned source hashes")
    print("Checked 4 upload tags and 6 immutable snapshots")
