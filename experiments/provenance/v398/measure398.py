"""Generate only synthetic controls. Each key is solved once and reused across matched pairs."""

import gzip
import resource
import shutil
import sys
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from itertools import repeat
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v391"))
from ends391 import compare, observe
from register398 import encode, fixed, need, read, sha

TOOLS = [
    "9ced2f7a1c6b86d36dfdf226d0d4c7184208c287797d3787fdfffeeefcfbcc5f",
    "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f",
]
BRANCH = "no_boundary_outcome_saved_entry_branch"


def raw_files(root, work, audit):
    # Only internally generated file names are allowed when replaying each local packet.
    if audit:
        for name, text in read(gzip.decompress(root.read_bytes())).items():
            p = Path(name)
            need(
                not p.is_absolute() and ".." not in p.parts and 2 <= len(p.parts) <= 4,
                "packet",
            )
            (work / p).parent.mkdir(exist_ok=True, parents=True)
            (work / p).write_bytes(text.encode())


def solve(d, b, k, audit):
    pack = d / (k + ".log.gz")
    target = d / (k + ".graph.gz")
    with TemporaryDirectory(dir=d) as tmp:
        w = Path(tmp)
        raw_files(pack, w, audit)
        row = observe(w, k, b, audit)
        need(
            len(row["schema"]) == 137
            and sha(encode(row["graph"])) == row["summary"]["projection"],
            "schema",
        )
        if not audit:
            payload = {
                str(p.relative_to(w)): p.read_bytes().decode()
                for p in w.rglob("*")
                if p.is_file()
            }
            pack.write_bytes(gzip.compress(encode(payload), compresslevel=2, mtime=0))
            target.write_bytes(gzip.compress(encode(row), mtime=0))
        need(gzip.decompress(target.read_bytes()) == encode(row), "graph")
    return [
        sha(pack.read_bytes()),
        sha(target.read_bytes()),
        row["model"],
        row["probe"],
        row["log"],
        row["summary"]["projection"],
    ]


@lru_cache(maxsize=24)
def graph(root, k):
    return read(gzip.decompress((root / (k + ".graph.gz")).read_bytes()))


def evaluate(root, pair):
    x, y = (graph(root, k) for k in pair)
    senders = {f"pc_j{i}" for i, j in enumerate(x["jobs"]) if j[0] == 0}
    pcs = {f"pc_j{i}" for i in range(len(x["jobs"]))}
    need(len(senders) == 5 and len(pcs) == 7, "jobs")
    stages = []
    for scope, index in ((set(), 0), (set(), 1), (senders, 1), (pcs, 1)):
        u, v, w = compare(x, y, scope, index)
        need(v + u > 0 and v + w > 0, "nonempty")
        if not scope:
            name = "reachable" if index else "initial"
            need([u + v, w + v] == [int(t["summary"][name]) for t in (x, y)], "counts")
        stages.append([u, v, w])
    keys = [
        BRANCH,
        "no_boundary_outcome_saved",
        "no_pr_artifact_boundary",
        "to_success",
    ]
    return [*stages, *[[r["answers"][n] for n in keys] for r in (x, y)]]


def diff(rows, ref):
    errors = []
    for key, r in rows.items():
        a, b = key.split("/")
        same, x, y = ref[a, b]
        equal = [u == w == 0 for u, v, w in r[:4]]
        if [equal[0], equal[2], equal[3], r[4][0], r[5][0]] != [True, same, same, x, y]:
            errors.append(key)
    return errors


def main(root, b, mode, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def tools():
        return [sha(path.read_bytes()) for path in (b, Path(shutil.which("NuSMV")))]

    need(tools() == TOOLS and mode in ("pilot", "full"), "tools")
    spec, ref = fixed()
    pilot = [tuple(p) for p in spec["pilot"]]
    pairs = pilot if mode == "pilot" else list(ref)
    d = root / "models"
    if mode == "pilot" and not audit:
        d.mkdir()
    known = {}
    if mode == "full":
        small = read((root / "pilot.json").read_bytes())
        need(
            small["spec"] == spec
            and not diff(small["pairs"], ref)
            and small["tools"] == TOOLS,
            "pilot",
        )
        known = small["models"]
    keys = sorted({k for p in pairs for k in p})
    todo = [k for k in keys if k not in known]
    entries = dict(known)
    with ProcessPoolExecutor(6) as workers:
        for start in range(0, len(todo), 256):
            need(shutil.disk_usage(root).free > 35 * 1024**3, "disk")
            batch = todo[start : start + 256]
            result = workers.map(solve, repeat(d), repeat(b), batch, repeat(audit))
            entries.update(zip(batch, result, strict=True))
            print(len(entries), "/", len(keys), "models", flush=True)
        for k, v in entries.items():
            need(
                [sha((d / (k + s)).read_bytes()) for s in (".log.gz", ".graph.gz")]
                == v[:2],
                "hash",
            )
        obs = {
            "/".join(p): value
            for p, value in zip(
                pairs,
                workers.map(evaluate, repeat(d), pairs, chunksize=12),
                strict=True,
            )
        }
    need(tools() == TOOLS, "stable")
    out = {
        "tools": TOOLS,
        "spec": spec,
        "models": entries,
        "pairs": obs,
        "mismatches": diff(obs, ref),
    }
    target = root / (mode + ".json")
    if not audit:
        target.write_bytes(encode(out))
    need(read(target.read_bytes()) == out, "replay")
    print(
        len(obs),
        "pairs",
        len(out["mismatches"]),
        "differences",
        out["mismatches"][:4],
        flush=True,
    )


if __name__ == "__main__":
    main(
        Path(sys.argv[1]).resolve(),
        Path(sys.argv[2]).resolve(),
        sys.argv[3],
        "--audit" in sys.argv,
    )
