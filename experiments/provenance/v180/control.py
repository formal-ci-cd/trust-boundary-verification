"""A specific new fourth outcome, separate from the preserved three original cases."""

import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v179"))
from endings import digest, dump, files, need

SOURCE = "2eb3889d2d766d4d2809674d589a298a303b3ddc5883835f930a8bc6a841eff4"
REPORT = "0b4dbbbb041685990754e6416280127d0020b3baf04c7afd6b60898282e1bdae"


def concrete(include, fetch):
    with TemporaryDirectory() as tmp:
        p = Path(tmp)
        (p / "bundle").mkdir()
        (p / "Makefile").write_text("all:\n\t@echo card > bundle/.only\n")
        subprocess.run(
            ["make", "-rR", "all"],
            cwd=p,
            env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=4,
            check=True,
        )
        content = (p / "bundle/.only").read_bytes()
        need(content == b"card\n", "source")
        files = [
            x
            for x in (p / "bundle").iterdir()
            if x.is_file() and (include or not x.name.startswith("."))
        ]
        received = False
        if files:
            with ZipFile(p / "obj.zip", "x") as f:
                for x in files:
                    f.write(x, x.name)
            if fetch:
                with ZipFile(p / "obj.zip") as f:
                    need(
                        f.namelist() == [".only"] and f.read(".only") == content, "zip"
                    )
                    received = True
        return {"nonempty": True, "saved": bool(files), "received": received}


def data(*params):
    out = files(*params[:-1])
    if params[-1]:
        text = out["source.yml"]
        need(text.count(b"path: bundle/\n") == 1, "selector")
        out["source.yml"] = text.replace(
            b"path: bundle/\n", b"path: bundle/\n          include-hidden-files: true\n"
        )
    return out


def design(src):
    blob = src.read_bytes()
    need(digest(blob) == SOURCE, "prior selection")
    summary = (V / "v179/results.json").read_bytes()
    need(digest(summary) == REPORT, "first answers")
    old = json.loads(blob)
    out = {}
    for k in json.loads(summary)["mismatch"]:
        r = old[k]
        params = r["params"]
        _, _, _, _, fetch, _, _, _ = params
        need(params[:4] == [True, False, True, True] and params[6], "subset")
        for keep in [False, True]:
            example = concrete(keep, fetch)
            exp = r["expected"].copy()
            exp["without_save"] |= not example["saved"]
            exp["no"] |= not example["received"]
            exp["no_filter_explanation"] = False
            spec = [*params, keep]
            out[k + "-" + str(int(keep))] = {
                "params": spec,
                "files": {n: digest(z) for n, z in data(*spec).items()},
                "local": example,
                "expected": exp,
            }
    need(len(out) == 16, "size")
    return out


if __name__ == "__main__":
    p = Path(sys.argv[2])
    dump(p, design(Path(sys.argv[1])))
    print(digest(p.read_bytes()))
