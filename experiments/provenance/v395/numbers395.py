"""Distinguish bare YAML numbers from explicitly supplied strings on all three paths."""

import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v393"))
from guards393 import base, case, dump, encode, need, read, sha

# Literal YAML, right hand side of the guard, expected equality before narrowing, keep.
VALUES = [
    ("false", "false", True, True),
    ("false", "true", False, True),
    ("0", "0", True, True),
    ("9007199254740991", "9007199254740991", True, True),
    ("-9007199254740991", "-9007199254740991", True, True),
    ("9007199254740992", "9007199254740992", True, False),
    ("9007199254740993", "9007199254740992", False, False),
    ("-9007199254740993", "-9007199254740993", True, False),
    ("1.5", "1.5", True, False),
    ("'1.5'", "1.5", True, True),
    ("'9007199254740993'", "9007199254740993", True, True),
    ("'9007199254740993'", "9007199254740992", False, True),
]


def cases():
    for i, (raw, literal, positive, keep) in enumerate(VALUES):
        for path in ("caller", "default", "matrix"):
            y, _ = case(3, 2, 1, 1)
            a = y["wrapper0.yml"].decode().replace("== 'yes'", f"== '{literal}'")
            source = y["source.yml"].decode()
            call = "        with:\n          enable: 'YES'\n"
            need(source.endswith(call), "caller")
            if path == "default":
                source = source.removesuffix(call)
                a = a.replace("required: true", f"default: {raw}")
            elif path == "caller":
                source = source.replace("'YES'", raw)
            else:
                source = source.replace("'YES'", "${{ matrix.value }}").replace(
                    "    steps:",
                    f"    strategy:\n      matrix:\n        value: [{raw}]\n    steps:",
                )
            y["source.yml"] = source.encode()
            y["wrapper0.yml"] = a.encode()
            table = read(y["actions.json"])
            table["lab/wrapper0@v1"]["sha256"] = sha(y["wrapper0.yml"])
            y["actions.json"] = encode(table)
            yield f"{path}-{i:02}", y, positive, keep


def signature():
    return sha(
        encode(
            {
                k: [{n: sha(v) for n, v in y.items()}, w, keep]
                for k, y, w, keep in cases()
            }
        )
    )


def check(out, after):
    rows = out["rows"]
    need(
        out["pin"] == signature()
        and out["solver"] == base.SOLVER
        and rows.keys() == {k for k, *_ in cases()},
        "scope",
    )
    good = pos = 0
    for k, _, w, keep in cases():
        v = rows[k]
        if not keep and (after or k.startswith("matrix")):
            need("Composite" in v.get("rejection", ""), (k, v))
            continue
        need(v.get("receipt") == [w] and v["sites"] == [1], (k, v))
        good += 1
        pos += int(w)
    print(good, "accepted", len(rows) - good, "rejected", pos, "possible", flush=True)


def main(d, b, after, audit):
    def version():
        return {
            "bin": sha(b.read_bytes()),
            "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
        }

    if not audit:
        d.mkdir()
    out = version()
    with ThreadPoolExecutor(3) as pool:
        jobs = {k: pool.submit(base.trial, d, b, k, y, audit) for k, y, _, _ in cases()}
        rows = {k: t.result() for k, t in jobs.items()}
    need(out == version(), "tools")
    out.update(rows=rows, pin=signature())
    if not audit:
        dump(d / "results.json", out)
    need(out == read((d / "results.json").read_bytes()), "replay")
    check(out, after)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        first, last = [
            read((D / (k + ".json")).read_bytes()) for k in ("before", "after")
        ]
        check(first, False)
        check(last, True)
        need(
            all(
                first["rows"][k] == v for k, v in last["rows"].items() if "receipt" in v
            ),
            "changed control",
        )
    else:
        main(
            Path(sys.argv[1]),
            Path(sys.argv[2]).resolve(),
            sys.argv[3] == "after",
            "--audit" in sys.argv,
        )
