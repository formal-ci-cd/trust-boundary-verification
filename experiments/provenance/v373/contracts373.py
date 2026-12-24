"""Read the fixed distributed Action files as text only. No JS execution or fetching."""

import ast
import json
import re
import sys
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
REF = HERE.parents[2] / "assets/action-references.json"


def need(v, message):
    if not v:
        raise ValueError(message)


def extract(path):
    blob = path.read_bytes()
    text = blob.decode()
    source = text.splitlines()

    def where(token):
        lines = [i + 1 for i, s in enumerate(source) if token in s]
        need(len(lines) == 1, (token, lines))
        return lines[0]

    start = where("const invalidArtifactFilePathCharacters = new Map")
    offset = where("const invalidArtifactNameCharacters = new Map")
    valid = where("function validateArtifactName(name)")

    def codes(low, high):
        values = []
        for s in source[low : high - 1]:
            part = re.match(r"\s*\[('(?:[^'\\]|\\.)*'),", s)
            if part:
                values.append(ord(ast.literal_eval(part[1])))
        return sorted(values)

    file = codes(start, offset)
    extra = codes(offset, valid)
    need(
        file == [10, 13, 34, 42, 58, 60, 62, 63, 124] and extra == [47, 92],
        "character sets",
    )
    need(
        any("...invalidArtifactFilePathCharacters" in s for s in source[offset:valid]),
        "inheritance",
    )
    validate = next(
        i + 1
        for i, s in enumerate(source)
        if re.search(r"validateArtifactName\)?\(name\);", s)
    )
    need(
        valid < validate
        and "if (!name)" in source[valid]
        and any("name.includes(" in line for line in source[valid : valid + 12]),
        "validation",
    )
    kind = path.stem.split("-")[1]
    if kind == "upload":
        empty = where("if (searchResult.filesToUpload.length === 0)")
        delete = where("deleteArtifactIfExists(inputs.artifactName)")
        call = where("inputs.artifactName, searchResult.filesToUpload,")
        need(empty < delete < call, "upload sequence")
        entries = {"empty": empty, "delete": delete, "upload": call}
    else:
        call = where("inputs.name, searchResult.filesToUpload,")
        delete = where("const deletePromises = artifacts.map(")
        need(call < delete, "merge sequence")
        entries = {"merge": call, "delete_sources": delete}
    return {
        "sha256": sha256(blob).hexdigest(),
        "path_codes": file,
        "name_extra": extra,
        "definition": valid,
        "call": validate,
        "sequence": entries,
    }


def check(rows):
    refs = json.loads(REF.read_bytes())["references"]
    need(len(rows) == 8, "files")
    for k, v in rows.items():
        rev = refs["actions/upload-artifact@" + k.split("/")[0]]["revision"]
        need(
            v["revision"] == rev
            and v["path_codes"] == [10, 13, 34, 42, 58, 60, 62, 63, 124]
            and v["name_extra"] == [47, 92]
            and len(bytes.fromhex(v["sha256"])) == 32,
            "pin",
        )
    print("8 bundles, 11 forbidden code points")


def inventory(d):
    refs = json.loads(REF.read_bytes())["references"]
    rows = {}
    for v in range(4, 8):
        rev = refs[f"actions/upload-artifact@v{v}"]["revision"]
        for name in ("upload", "merge"):
            key = f"v{v}/{name}"
            p = d / f"{rev}-{name}.js"
            rows[key] = {"revision": rev, **extract(p)}
    return rows


if __name__ == "__main__":
    if len(sys.argv) == 1:
        check(json.loads((HERE / "contracts.json").read_bytes()))
    else:
        print(json.dumps(inventory(Path(sys.argv[1])), sort_keys=True, indent=2))
