"""Revisit all pairs in which only the two shared-start answers moved, with both token settings."""

import gzip
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / n) for n in ("v505", "v473", "v471")]
from archive473 import measured as supplementary
from inputs471 import index
from measure467 import compile_verify
from measure505 import (
    PAIR,
    TOOLS,
    at,
    encode,
    inputs,
    measured,
    read,
    require,
    sha,
    signature,
)


def flags(code, j):
    profile = code[3 + 18 * j : 3 + 18 * (j + 1)]
    out = ""
    for i in (0, 1):
        choices = [m for m, c in enumerate(profile[8 * i : 8 * i + 8]) if c == "1"]
        out += (
            "".join("1" if any(m & v == v for m in choices) else "0" for v in (1, 2, 3))
            + profile[16 + i]
        )
    return out


def jobs():
    actual, old, _ = measured()
    addition, added, _ = supplementary()
    pairs = []
    for left, right in PAIR:
        a, b = actual[left], actual[right]
        diff = [i for i in range(75) if a[i] != b[i]]
        if not diff or any(i < 3 or (i - 3) % 18 < 16 for i in diff):
            continue
        j = (diff[0] - 3) // 18
        require(
            j in (1, 3)
            and diff == [19 + 18 * j, 20 + 18 * j]
            and a[diff[0] : diff[1] + 1] == "00"
            and b[diff[0] : diff[1] + 1] == "11",
            (left, right),
        )
        pairs.append((left, right, j))
    require(len(pairs) == 54 and (12742, 12750, 3) in pairs, "eligible")
    for a, b, j in pairs:
        for idx in (a, b):
            for token in "u01":
                y = inputs(*at(idx))
                pin, ref = old[idx], actual[idx]
                if token != "u":
                    cfg = read(y["settings.json"])
                    cfg["send_write_tokens"] = token == "1"
                    y["settings.json"] = encode(cfg)
                    pin = ref = None
                    if token == "1" and at(idx)[-1] == "SFrw":
                        offset = index(idx, "SFrw", "1")
                        pin, ref = added[offset], addition[offset]
                want = (
                    "0100"
                    if token == "1"
                    else "1101"
                    if idx == b
                    else "1000"
                    if token == "0"
                    else "1100"
                )
                yield (
                    f"{idx}-{token}",
                    y,
                    [
                        "pilot" if a == 12742 else "rest",
                        idx,
                        token,
                        j,
                        signature(y),
                        want * 2,
                        pin,
                        ref,
                    ],
                )


def schedule():
    return {k: item for k, _, item in jobs()}


def panel(g):
    ref = schedule()
    require(
        len(ref) == 324
        and ref == read(gzip.decompress((D / "expected.json.gz").read_bytes()))
        and g in ("pilot", "rest"),
        "registered",
    )
    return {k: r for k, r in ref.items() if r[0] == g}


def check(g, doc):
    cohort = panel(g)
    require(doc["tools"] == TOOLS and doc["rows"].keys() == cohort.keys(), g)
    totals = Counter()
    for k, r in doc["rows"].items():
        _, _, _, j, _, expected, pin, old = cohort[k]
        require(k == r[0], k)
        if r[1] != "ok":
            totals["unknown"] += 1
            continue
        got, model = r[2:4]
        require(len(got) == 75 and r[7] == 178 and set(got) <= set("01"), k)
        if old is not None:
            require(got == old and model == pin, k)
            totals["prior"] += 1
        totals.update(
            complete=1,
            questions=r[7],
            compared=8,
            different=sum(a != b for a, b in zip(flags(got, j), expected, strict=True)),
        )
    print(g, totals, flush=True)
    return totals


def run(root, b, g):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def tools():
        return [sha(p.read_bytes()) for p in (b, Path(shutil.which("NuSMV")))]

    require(tools() == TOOLS, "tools")
    if g == "rest":
        old = check(
            "pilot", read(gzip.decompress((root / "pilot.json.gz").read_bytes()))
        )
        require(old["complete"] == 6 and not old["different"], "pilot")
    cohort = panel(g)
    todo = {k: y for k, y, r in jobs() if k in cohort}
    with ThreadPoolExecutor(6) as pool:
        rows = dict(
            zip(
                todo,
                pool.map(lambda k: compile_verify(root, b, k, todo[k], "abcd"), todo),
                strict=True,
            )
        )
    doc = {"tools": tools(), "rows": rows}
    with (root / (g + ".json.gz")).open("xb") as f:
        f.write(gzip.compress(encode(doc), mtime=0))
    check(g, doc)


if __name__ == "__main__":
    if sys.argv[1:] == ["--register"]:
        with (D / "expected.json.gz").open("xb") as out:
            out.write(gzip.compress(encode(schedule()), mtime=0))
    elif len(sys.argv) == 1:
        for g in ("pilot", "rest"):
            check(g, read(gzip.decompress((D / (g + ".json.gz")).read_bytes())))
    else:
        d, b, g = sys.argv[1:]
        run(Path(d), Path(b).resolve(), g)
