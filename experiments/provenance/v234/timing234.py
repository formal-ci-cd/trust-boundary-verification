"""A one-line dependency treatment, predicted from the two possible helper orders."""

import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v211"))
from design211 import encode, generate, plan, require, sha

WAIT = "    needs: [author1, author2]\n"


def files(args, late):
    y = generate(*args)
    t = y["source.yml"].decode()
    t = t.replace(
        "  author0:\n", "  author0:\n" + (WAIT if late else "") + "    if: always()\n"
    )
    t = t.replace("  author1:\n", "      - run: echo finished\n  author1:\n")
    y["source.yml"] = t.encode()
    return y


def design():
    out = {}
    for k, r in plan().items():
        a, b, same, gate, write = r["args"]
        # A precedes B, or B precedes A. The later helper fails on equal names.
        received = []
        for last in (b, a):
            result = "failure" if same and last == "N" else "success"
            received.append(gate in ("all", result))
        yes = any(received)
        no = not all(received)
        early = files(r["args"], False)
        for when in ("early", "late"):
            late = when == "late"
            y = files(r["args"], late)
            require(
                y["source.yml"].replace(WAIT.encode(), b"") == early["source.yml"]
                and y["source.yml"].count(WAIT.encode()) == int(late),
                "only treatment",
            )
            out[k + "-" + when] = {
                "args": r["args"],
                "late": late,
                "sha": {n: sha(blob) for n, blob in y.items()},
                "predicted": {
                    "yes": yes,
                    "no": no,
                    "write": yes and write,
                    "branch": yes and no and not late,
                    "later": False,
                },
            }
    require(len(out) == 96, "size")
    return out


if __name__ == "__main__":
    d = design()
    print(sha(encode(d)), sum(r["predicted"]["branch"] for r in d.values()))
