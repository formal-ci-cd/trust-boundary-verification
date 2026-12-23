"""Scale C-013 with a single change to B's overwrite flag."""

import json
import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v247"), str(V / "v250")]
from design247 import material
from design250 import design, encode, inputs, require, sha

BASE = next(f for k, f, _ in material() if k == "C-013")
SITE = b"      - uses: actions/"


def fixture(n, chain, overwrite, sender):
    y = BASE.copy()
    a, rest = y["source.yml"].split(b"  b:\n")
    b, c = rest.split(b"  c:\n")
    require(
        b.count(b"overwrite: false") == 1 and c.count(b"overwrite: true") == 1,
        "identity",
    )
    if overwrite:
        b = b.replace(b"overwrite: false", b"overwrite: true")
    suffix = inputs(n, False, chain)["source.yml"].removeprefix(
        inputs(3, False, chain)["source.yml"]
    )
    require(suffix.count(b"runs-on:") == n - 3, "padding")

    def named(blob, step):
        return blob.replace(SITE, b"      - id: " + step + b"\n        uses: actions/")

    y["source.yml"] = named(a + b"  b:\n" + b + b"  c:\n" + c + suffix, b"publish")
    y["reader.yml"] = named(y["reader.yml"], b"inspect")
    cfg = json.loads(y["settings.json"])
    cfg.update(
        require_artifact_selection=True,
        denied_artifact_route={
            "from_job": sender,
            "from_step": "publish",
            "to_job": "report",
            "to_step": "inspect",
            "name": "card",
        },
    )
    y["settings.json"] = encode(cfg)
    return y


def table():
    rows = {}
    for k, record in design().items():
        n, overwrite, chain = record["args"]
        key = k.rsplit("-", 1)[0] + ("-replace" if overwrite else "-plain")
        y = {s: fixture(n, chain, overwrite, s) for s in ("b", "c")}
        require(all(y["b"][f] == y["c"][f] for f in ["source.yml", "reader.yml"]), key)
        if overwrite:
            other = fixture(n, chain, False, "b")
            require(
                sum(
                    u != v
                    for u, v in zip(
                        y["b"]["source.yml"].splitlines(),
                        other["source.yml"].splitlines(),
                        strict=True,
                    )
                )
                == 1,
                key,
            )
        rows[key] = {
            "args": [n, chain, overwrite],
            "sha": {s: {t: sha(b) for t, b in f.items()} for s, f in y.items()},
            "expected": {"b_saved": True, "b_report": overwrite, "c_report": True},
        }
    require(len(rows) == 26, "inventory")
    return rows


if __name__ == "__main__":
    print(sha(encode(table())))
