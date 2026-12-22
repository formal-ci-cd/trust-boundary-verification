"""Oracle for a closed lab example. Commands here are authored constants, not YAML code."""

import json
import subprocess
import sys
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v156"))
from fixtures156 import digest, dump, inputs, need

RECIPES = {
    "same": "echo generated > bundle/card.txt",
    "other": "echo other > bundle/other.txt",
    "empty": ":",
}


def local(build, sibling, folder, upload, download, write):
    outcomes = {}
    for case, operation in RECIPES.items():
        with TemporaryDirectory() as tmp:
            p = Path(tmp)
            (p / "bundle").mkdir()
            (p / "Makefile").write_text("all:\n\t@" + operation + "\n")
            if build:
                subprocess.run(
                    ["make", "-rR", "all"],
                    cwd=p,
                    env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"},
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    timeout=4,
                    check=True,
                )
            if sibling:
                (p / "bundle/sibling.txt").write_bytes(b"sibling\n")
            selected = [
                f
                for f in sorted((p / "bundle").iterdir())
                if f.is_file() and (folder or f.name == "card.txt")
            ]
            saved = bool(selected) and upload
            if saved:
                with ZipFile(p / "obj.zip", "x") as z:
                    for f in selected:
                        z.write(f, f.name)
            receipts = []
            if download and saved:
                (p / "inbox").mkdir()
                with ZipFile(p / "obj.zip") as z:
                    need(
                        sorted(z.namelist()) == [f.name for f in selected], "inventory"
                    )
                    for f in selected:
                        dst = p / "inbox" / f.name
                        dst.write_bytes(z.read(f.name))
                        need(f.read_bytes() == dst.read_bytes(), "payload")
                        receipts.append(f.name)
            outcomes[case] = {
                "save": saved,
                "p2": bool(receipts),
                "write": bool(receipts) and write,
                "received": receipts,
                "consistent": (not upload or bool(selected)),
            }
    return outcomes


def document(build, sibling, folder, upload, download, write, assume):
    src = f"""    steps:
      - run: mkdir -p bundle
      - if: {str(build).lower()}
        run: make
      - if: {str(sibling).lower()}
        run: echo sibling > bundle/sibling.txt
      - if: {str(upload).lower()}
        uses: actions/upload-artifact@v4
        with:
          name: parcel
          path: {"bundle/" if folder else "bundle/card.txt"}
          if-no-files-found: warn
"""
    dst = f"""    permissions: {{actions: read, contents: {"write" if write else "read"}}}
    steps:
      - if: {str(download).lower()}
        uses: actions/download-artifact@v4
        with:
          name: parcel
          github-token: ${{{{ github.token }}}}
          run-id: ${{{{ github.event.workflow_run.id }}}}
          path: inbox
"""
    f = inputs("pull_request", True, src, dst)
    cfg = json.loads(f["settings.json"])
    cfg["trace_upload_presence"] = True
    if assume:
        cfg["assume_upload_input_at"] = ["source.yml:jobs.send.steps[3]"]
    f["settings.json"] = json.dumps(cfg, sort_keys=True).encode()
    return f


def registry():
    rows = {}
    for i, params in enumerate(product([False, True], repeat=6)):
        actual = local(*params)
        for assume in [False, True]:
            valid = [v for v in actual.values() if not assume or v["consistent"]]
            pred = (
                {k: any(v[k] for v in valid) for k in ("save", "p2", "write")}
                if valid
                else None
            )
            spec = [*params, assume]
            files = {n: digest(f) for n, f in document(*spec).items()}
            rows[f"b{i:02d}-{int(assume)}"] = {
                "params": spec,
                "files": files,
                "reference": actual,
                "expected": pred,
            }
    need(
        len(
            {
                (r["files"]["source.yml"], r["files"]["reader.yml"])
                for r in rows.values()
            }
        )
        == 64,
        "units",
    )
    return rows


if __name__ == "__main__":
    p = Path(sys.argv[1])
    rows = registry()
    dump(p, rows)
    print(digest(p.read_bytes()))
    for a in [False, True]:
        v = [r["expected"] for r in rows.values() if r["params"][-1] == a]
        print(a, len(v), v.count(None), sum(x["p2"] for x in v if x))
