"""Record the actual files consumed by the 8ecb091 matrix before its temporary dirs close."""
import contextlib
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main(base):
    root = base / "old"
    sys.path.insert(0, str(root))
    from tests import test_supported_subset_yaml_matrix as matrix
    index = json.loads((root / "results/paper-evidence/evidence-index.json").read_text())
    out = base / "captured"
    out.mkdir()
    temporary, record = tempfile.TemporaryDirectory, matrix.record
    copies, rows = [], []

    @contextlib.contextmanager
    def keep(*args, **kwargs):
        with temporary(*args, **kwargs) as tmp:
            yield tmp
            if (Path(tmp) / ".github/workflows").is_dir():
                d = out / f"run-{len(copies):02}"
                shutil.copytree(tmp, d)
                copies.append(d)

    def note(*args, **kwargs):
        record(*args, **kwargs)
        row = matrix.EVALUATION_ROWS[-1]
        if row != index["matrix"]["rows"][len(rows)]:
            raise ValueError("October evidence differs")
        d = copies[-1]
        files = {p.name: digest(p) for p in sorted((d / ".github/workflows").glob("*.y*ml"))}
        rows.append(dict(run=d.name, files=files, **row))

    tempfile.TemporaryDirectory, matrix.record = keep, note
    try:
        result = unittest.TextTestRunner().run(unittest.defaultTestLoader.loadTestsFromModule(matrix))
    finally:
        tempfile.TemporaryDirectory, matrix.record = temporary, record
    if not result.wasSuccessful() or result.skipped or len({r["run"] for r in rows}) != 68:
        raise ValueError("incomplete replay")
    (out / "rows.json").write_text(json.dumps(rows, indent=2) + "\n")
    print("68 matching rows,", len({tuple(r["files"].items()) for r in rows}), "distinct workflow sets")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
