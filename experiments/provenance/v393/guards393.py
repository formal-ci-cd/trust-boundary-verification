"""String inputs in nested composite conditions and explicit inline controls."""

import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v382"))
from panel382 import base, dump, encode, need, pair, read, sha

VALUES = ["", "false", "0", "YES", "no"]
EXP = [
    ("inputs.enable", "01111"),
    ("inputs.enable != ''", "01111"),
    ("inputs.enable == 'yes'", "00010"),
    ("!inputs.enable", "10000"),
    ("inputs.enable && inputs.enable != 'no'", "01110"),
    (
        "(inputs.enable == 'yes' || inputs.enable == '0') && inputs.enable != ''",
        "00110",
    ),
]


def case(i, j, active, depth):
    guard, truth = EXP[j]
    enabled = active and truth[i] == "1"
    data = pair(depth, active, True, False)
    if depth == 0:
        data["source.yml"] = data["source.yml"].replace(
            b"      - uses: actions/upload-artifact@v4\n"
            + (b"" if active else b"        if: false\n"),
            b"      - uses: actions/upload-artifact@v4\n        if: "
            + (b"true" if enabled else b"false")
            + b"\n",
        )
    else:
        data["source.yml"] += (
            "        with:\n          enable: '" + VALUES[i] + "'\n"
        ).encode()
        table = read(data["actions.json"])
        for entry in table.values():
            n = entry["path"]
            raw = (
                data[n]
                .decode()
                .replace(
                    "runs:\n",
                    "inputs:\n  enable: {description: toggle, required: true}\nruns:\n",
                )
            )
            if "upload-artifact" in raw:
                text = guard if j in (0, 1, 2) else "${{ " + guard + " }}"
                raw = raw.replace(
                    "        with:\n", "        if: " + text + "\n        with:\n"
                )
            else:
                raw += "        with:\n          enable: ${{ inputs.enable }}\n"
            data[n] = raw.encode()
            entry["sha256"] = sha(data[n])
        data["actions.json"] = encode(table)
    return data, bool(enabled)


def cases():
    for i, j, a, d in product(
        range(len(VALUES)), range(len(EXP)), (0, 1), (0, 1, 2, 9)
    ):
        yield f"{i}{j}{a}-{d}", *case(i, j, a, d)


def signature():
    return sha(
        encode({k: [{n: sha(v) for n, v in y.items()}, want] for k, y, want in cases()})
    )


def check(out, after):
    rows = out["rows"]
    need(
        out["pin"] == signature()
        and out["solver"] == base.SOLVER
        and rows.keys() == {k for k, y, w in cases()}
        and len(rows) == 240,
        "scope",
    )
    count = positive = 0
    for k, _, want in cases():
        v = rows[k]
        if not after and not k.endswith("-0"):
            need("未解決" in v.get("rejection", ""), (k, v))
            continue
        need(
            v.get("receipt") == [want]
            and v["sites"] == [1]
            and v["model"] == rows[k[:4] + "0"]["model"],
            (k, v),
        )
        count += 1
        positive += int(want)
    print(
        count,
        "accepted",
        len(rows) - count,
        "rejected",
        positive,
        "possible",
        flush=True,
    )


def main(d, b, after, audit):
    def versions():
        return {
            "bin": sha(b.read_bytes()),
            "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
        }

    out = versions()
    if not audit:
        d.mkdir()
    with ThreadPoolExecutor(3) as pool:
        todo = {k: pool.submit(base.trial, d, b, k, y, audit) for k, y, _ in cases()}
        rows = {k: t.result() for k, t in todo.items()}
    need(versions() == out, "tools")
    out.update(rows=rows, pin=signature())
    if not audit:
        dump(d / "results.json", out)
    need(read((d / "results.json").read_bytes()) == out, "repeat")
    check(out, after)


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
