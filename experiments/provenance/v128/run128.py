from pathlib import Path
import sys, argparse, runpy
from extended import matrix128

base = Path(__file__).resolve().parents[1] / "v123"
sys.path.insert(0, str(base))
from probe123 import main, generate, require, read, digest, sha
score = runpy.run_path(str(base / "score.py"))["score"]

MATRIX = "192311ca3badd91404f1fce2c0291b174814cff05db83793ec1173d8da35d3a8"
PREDICTION = "46a1f3382fbca92ccae0ef7b3c534170d53394fb934564a8feb98b7a95dd01fb"
TRUTH = "ba4c6ef613e648751b9c448ad128a377ec6dc41b02653e495d8c69f37678e187"


def synthetic(ref):
    rows = dict(matrix128())
    require(
        digest(ref / "plan.json") == MATRIX and rows == read(ref / "plan.json"),
        "matrix",
    )
    for k, r in rows.items():
        for mode in ("default", "include", "cache"):
            f = generate(r, mode)
            if r.get("removed"):
                h = f["source.yml"]
                require(h.count(b"      - if: true") == 1, "remove point")
                f["source.yml"] = h.replace(
                    b"      - if: true", b"      - run: rm dist/a.txt\n      - if: true"
                )
            yield (
                k + "-" + mode,
                f,
                dict(files={n: sha(data) for n, data in f.items()}, mode=mode, cell=k),
            )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for n in ("binary", "source", "dest"):
        p.add_argument(n, type=Path)
    for n in ("freeze", "audit", "score"):
        p.add_argument("--" + n, action="store_true")
    p.add_argument("--binary-pin", required=True)
    a = p.parse_args()
    a.pin = PREDICTION
    a.small = False
    if a.score:
        score(a.dest, a.source, [(MATRIX, TRUTH, PREDICTION)])
    else:
        main(a, synthetic)
