"""An explicit unused composite name must not become the name of any inner action."""

import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v382"))
from panel382 import base, dump, encode, need, pair, read, sha


def cases():
    for active, matching, outputs in product((0, 1), repeat=3):
        for kind in ("bare", "label", "status", "output"):
            y = pair(1, active, matching, True)
            if kind != "bare":
                y["source.yml"] = y["source.yml"].replace(
                    b"      - uses:", b"      - id: caller\n        uses:"
                )
            if kind in ("status", "output"):
                field = "outcome" if kind == "status" else "outputs.token"
                y["source.yml"] += (
                    "      - run: echo observed\n        env:\n          VALUE: ${{ steps.caller."
                    + field
                    + " }}\n"
                ).encode()
            if outputs:
                y["wrapper0.yml"] = (
                    y["wrapper0.yml"]
                    .replace(
                        b"runs:\n",
                        b"outputs:\n  token:\n    description: note\n    value: ${{ steps.save.outputs.artifact-id }}\nruns:\n",
                    )
                    .replace(b"      - uses:", b"      - id: save\n        uses:")
                )
                spec = read(y["actions.json"])
                spec["lab/wrapper0@v1"]["sha256"] = sha(y["wrapper0.yml"])
                y["actions.json"] = encode(spec)
            yield f"{active}{matching}{outputs}-{kind}", y
    for k, y, _ in base.cases():
        if k in (
            "composite",
            "sync-composite",
            "bare-composite",
            "async-bare-composite",
        ):
            yield k, y


def signature():
    return sha(encode({k: {n: sha(v) for n, v in y.items()} for k, y in cases()}))


def check(data, after):
    rows = data["rows"]
    need(
        set(rows) == {k for k, y in cases()}
        and len(rows) == 36
        and data["pin"] == signature()
        and data["solver"] == base.SOLVER,
        "scope",
    )
    count = pos = 0
    for k, y in cases():
        r = rows[k]
        if k.endswith("composite"):
            if k in ("composite", "async-bare-composite") or (
                k == "sync-composite" and not after
            ):
                need("rejection" in r, (k, r))
            else:
                need(
                    r["model"] == rows["bare-composite"]["model"]
                    and r["receipt"] == rows["bare-composite"]["receipt"],
                    (k, r),
                )
            continue
        bits, kind = k.split("-")
        if kind == "bare" or (kind == "label" and after):
            need(
                r.get("receipt") == [bits.startswith("11")]
                and r["model"] == rows[bits + "-bare"]["model"],
                (k, r),
            )
            need(
                r["diagnostics"].count("composite-unobserved-id")
                == int(kind == "label"),
                "id",
            )
            count += 1
            pos += r["receipt"][0]
        else:
            need("rejection" in r, k)
    print(
        count,
        "accepted",
        pos,
        "possible",
        32 - count,
        "rejected; four prior controls checked",
    )


def main(d, b, after, audit):
    if not audit:
        d.mkdir()
    stamp = [sha(p.read_bytes()) for p in (b, Path(shutil.which("NuSMV")))]
    with ThreadPoolExecutor(3) as pool:
        tasks = {k: pool.submit(base.trial, d, b, k, y, audit) for k, y in cases()}
        rows = {k: f.result() for k, f in tasks.items()}
    need(
        stamp == [sha(p.read_bytes()) for p in (b, Path(shutil.which("NuSMV")))],
        "tools",
    )
    data = {"bin": stamp[0], "solver": stamp[1], "pin": signature(), "rows": rows}
    if not audit:
        dump(d / "results.json", data)
    need(data == read((d / "results.json").read_bytes()), "archive")
    check(data, after)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        for name in ("before", "after"):
            check(read((D / (name + ".json")).read_bytes()), name == "after")
    else:
        main(
            Path(sys.argv[1]),
            Path(sys.argv[2]).resolve(),
            sys.argv[3] == "after",
            "--audit" in sys.argv,
        )
