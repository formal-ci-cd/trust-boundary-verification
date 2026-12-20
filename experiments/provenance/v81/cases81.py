"""Small two-writer fixtures. Compare object/member identity independently of bytes."""

from pathlib import Path
from itertools import product
import sys

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v79"))
from design import sha, canonical, fixture


def render(x):
    art = x["medium"] == "artifact"
    prep = "upload-artifact" if art else "cache/save"
    take = "download-artifact" if art else "cache/restore"
    name = "name" if art else "key"
    where = "inbox" if art else "container/"
    file = where.rstrip("/") + "/sample.txt"
    value = ["amber", "amber" if x["equal"] else "blue"]
    template = fixture(
        dict(
            x,
            create=True,
            save=True,
            receive=True,
            permission="read",
            after="keep",
            label="amber",
        )
    )
    token = ""
    if art:
        token = "\n".join(
            line
            for line in template["reader.yml"].decode().splitlines()
            if "run-id:" in line or "github-token:" in line
        )
    source = template["source.yml"].decode().split("jobs:\n")[0] + "jobs:\n"
    for j in range(2):
        source += f"""  writer{j}:
    runs-on: ubuntu-latest
    steps:
      - run: echo {value[j]} > container/sample.txt
      - if: {str(x["store" + str(j)]).lower()}
        uses: actions/{prep}@v4
        with:
          {name}: box{j}
          path: container/
"""
    target = template["reader.yml"].decode().split("    steps:\n")[0] + "    steps:\n"

    def local(code):
        return (
            "      - run: "
            + {
                "skip": "echo ready",
                "same": "echo amber > " + file,
                "delete": "rm " + file,
            }[code]
            + "\n"
        )

    target += local("same" if x["pre"] else "skip")
    for step, j in enumerate([1, 0] if x["reverse"] else [0, 1]):
        target += f"""      - if: {str(x["get" + str(j)]).lower()}
        continue-on-error: true
        uses: actions/{take}@v4
        with:
          {name}: box{j}
          path: {where}
"""
        if token:
            target += token + "\n"
        target += local(x["mid"] if step == 0 else ("same" if x["end"] else "skip"))
    return {
        "source.yml": source.encode(),
        "reader.yml": target.encode(),
        "settings.json": template["settings.json"],
    }


def reference(x):
    # Track identity by assignment, not by the text written to the file.
    stored = {i for i in [0, 1] if x["store" + str(i)]}
    can_read = x["enabled"] and (x["medium"] == "artifact" or x["origin"] == "main")
    received = set()
    current = "other" if x["pre"] else None
    kept = False
    for k, j in enumerate([1, 0] if x["reverse"] else [0, 1]):
        if can_read and j in stored and x["get" + str(j)]:
            received.add(j)
            current = j
        local = x["mid"] if k == 0 else ("same" if x["end"] else "skip")
        if local == "same":
            current = "other"
        if local == "delete":
            current = None
        if current in stored:
            kept = True
    return dict(
        initial=True,
        saved0=0 in stored,
        saved1=1 in stored,
        first=0 in received,
        second=1 in received,
        both=len(received) == 2,
        place=bool(received),
        broken=False,
        kept=current in stored and x["enabled"],
        ended=bool(received),
        from_fork=bool(received) and x["origin"] == "fork",
    )


def design():
    yes = [True, False]
    dims = dict(
        medium=["artifact", "cache"],
        origin=["fork", "main"],
        store0=yes,
        store1=yes,
        get0=yes,
        get1=yes,
        reverse=yes,
        mid=["same", "delete", "skip"],
        end=yes,
        equal=yes,
        pre=yes,
        enabled=yes,
    )
    for i, values in enumerate(product(*dims.values())):
        x = dict(zip(dims, values, strict=True))
        data = render(x)
        yield (
            f"g{i:04d}",
            dict(
                options=x,
                expected=reference(x),
                files={k: sha(v) for k, v in data.items()},
            ),
        )


if __name__ == "__main__":
    data = dict(design())
    out = Path(sys.argv[1])
    with out.open("xb") as f:
        f.write(canonical(data))
    print(len(data), sha(out.read_bytes()))
