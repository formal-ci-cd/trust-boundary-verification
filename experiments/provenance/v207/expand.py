"""Predeclare the missing conditional overwrite/continuation cells."""

import itertools
import json
import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v191"))
from series import dump, frozen, material, reference, require, sha


def expand(seq, gate, write, head):
    base = seq.translate(str.maketrans("FDL", "RRK"))
    files = material(base, gate, write)
    lines = files["source.yml"].decode().splitlines(keepends=True)
    positions = [i for i, s in enumerate(lines) if s.strip().startswith("- if:")]
    require(len(positions) == 3, "uploads")
    for i, kind in zip(positions[1:], seq, strict=True):
        if kind in "FDL":
            require(lines[i].strip() == "- if: true", "guard")
            eq = "==" if kind == "F" else "!="
            lines[i] = f"      - if: github.head_ref {eq} 'topic'\n"
    files["source.yml"] = "".join(lines).encode()
    if head != "free":
        config = json.loads(files["settings.json"])
        config["runs"][0]["head_branch"] = head
        files["settings.json"] = frozen(config)
    return files


def label(seq, gate, write, head):
    buckets = [{} for _ in range(3)]
    delivered = set()
    for topic in [False, True] if head == "free" else [head == "topic"]:
        # A prefix ends after the corresponding creation. The Boolean
        # denotes whether the earlier actions left an effective failure.
        histories = [((0,), False, 0)]
        for pos, kind in enumerate(seq, 1):
            after = []
            for events, failed, owner in histories:
                if (
                    (failed and kind != "A")
                    or kind == "S"
                    or (kind in "TF" and not topic)
                    or (kind in "DL" and topic)
                ):
                    after.append((events + ("skip",), failed, owner))
                    continue
                if kind != "C":
                    after.append((events + (pos,), failed, pos))
                after.append(
                    (events + ("collision",), failed or kind not in "KTL", owner)
                )
            histories = after
        for events, failed, owner in histories:
            hit = gate == "all" or ((gate == "failure") == failed)
            if hit:
                delivered.add(owner)
            for i, value in enumerate(events):
                if i != value:
                    continue
                possible = buckets[i].setdefault((topic, events[: i + 1]), set())
                if hit:
                    possible.add(owner)
    expected = {}
    for i, b in enumerate(buckets):
        expected[f"save{i}"] = bool(b)
        expected[f"get{i}"] = i in delivered
        expected[f"write{i}"] = write and i in delivered
        for j in range(i + 1, 3):
            key = f"{i}_{j}"
            expected["at" + key] = bool(b)
            expected["both" + key] = False
            expected["pair" + key] = any({i, j} <= v for v in b.values())
            expected["left" + key] = any(i in v for v in b.values())
            expected["right" + key] = any(j in v for v in b.values())
    if not set(seq) & set("FDL") and head == "free":
        require(
            all(expected[k] == v for k, v in reference(seq, gate, write).items()),
            "original",
        )
    return expected


def plan():
    rows = {}
    for x, y, gate, write, head in itertools.product(
        "SCRKTAFDL",
        "SCRKTAFDL",
        ["all", "success", "failure"],
        [False, True],
        ["free", "topic", "other"],
    ):
        args = [x + y, gate, write, head]
        files = expand(*args)
        rows[f"{x}{y}-{gate}-{int(write)}-{head}"] = {
            "args": args,
            "expected": label(*args),
            "sha": {k: sha(f) for k, f in files.items()},
        }
    require(len(rows) == 1458, "size")
    return rows


def prepare(d, audit):
    if not audit:
        d.mkdir()
        for folder in ["codeql", "zizmor"]:
            (d / folder).mkdir()
    data = plan()
    registry = {}
    for k, r in data.items():
        if not k.endswith("-free") or not set(k[:2]) & set("FDL"):
            continue
        f = expand(*r["args"])
        name = sha(f["source.yml"] + b"\0" + f["reader.yml"])[:16]
        folder = d / "inputs/0" / name / ".github/workflows"
        if not audit:
            folder.mkdir(parents=True)
        hashes = {}
        for filename in ["source.yml", "reader.yml"]:
            if not audit:
                (folder / filename).write_bytes(f[filename])
            hashes[filename] = sha((folder / filename).read_bytes())
            require(hashes[filename] == r["sha"][filename], k)
        require({p.name for p in folder.iterdir()} == hashes.keys(), "sources")
        registry[k[:-5]] = {"scanner": name, "hashes": hashes}
    require(
        len(registry) == len({r["scanner"] for r in registry.values()}) == 270,
        "extra inputs",
    )
    require(
        {r["scanner"] for r in registry.values()}
        == {p.name for p in (d / "inputs/0").iterdir()},
        "folders",
    )
    for n, value in [("plan", data), ("registry", registry)]:
        p = d / (n + ".json")
        if not audit:
            dump(p, value)
        require(p.read_bytes() == frozen(value), n)
    return registry


if __name__ == "__main__":
    d = Path(sys.argv[1])
    print(
        len(prepare(d, "--audit" in sys.argv)),
        sha((d / "plan.json").read_bytes()),
        sha((d / "registry.json").read_bytes()),
    )
