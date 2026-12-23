"""Re-evaluate frozen queries; allow only one exactly specified additional INIT."""

import resource
import shutil
import sys
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / f"v{i}") for i in (247, 248, 249)]
import check248
import probe249
from recount247 import data
from recount248 import score
from routes247 import PIN, dump, encode, material, read, registry, require, sha

HEAD = b"INIT event_r1 = v776f726b666c6f775f72756e -> head_branch_r1 = head_branch_r0\n"


def qualify(src):
    previous, base = data()
    fresh = read((src / "results.json").read_bytes())
    require(
        sha(encode(registry())) == fresh["design"] == PIN
        and fresh["meta"]["solver"] == previous["solver"],
        "registry",
    )
    require(base.keys() == fresh["rows"].keys() and len(base) == 573, "models")
    stats = Counter()
    targets = {}
    for k, (old, g, rows, digest) in base.items():
        with zipfile.ZipFile(src / (k + ".zip")) as z:
            model = z.read("pair.smv")
        now = fresh["rows"][k]
        require(sha(model) == now["model"], k)
        if old == now["model"]:
            stats["unchanged"] += 1
        else:
            require(
                model.count(HEAD) == 1 and sha(model.replace(HEAD, b"")) == old,
                (k, "unexpected SMV delta"),
            )
            stats["head_constraint"] += 1
        require(
            now["aggregate"] == list(g.values())
            and now["answers"] == [list(row.values()) for row in rows],
            k,
        )
        targets[k] = (now["model"], g, rows, digest)
    return fresh["meta"], targets, stats


def main(root, b, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    src = root / "v247"
    meta, target, stats = qualify(src)

    def stamp():
        return {
            "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
            "binary": sha(b.read_bytes()),
        }

    require(meta == stamp(), "executables")
    ref = registry()
    print("certified", stats, flush=True)
    results = {}
    for group in ("v249", "v248"):
        d = root / group
        if not audit:
            d.mkdir()
        if group == "v249":
            truth = probe249.reference()
            require(sha(encode(truth)) == probe249.PIN, "joint reference")
            tasks = {k: (src, d, k, ref[k], target[k], audit) for k in truth}
            worker = probe249.one
        else:
            tasks = {
                f"{k}-{i}": (d, b, k, y, i, rule, target[k], audit)
                for k, y, routes in material()
                for i, (rule, _) in enumerate(routes)
            }
            worker = check248.one
        rows = {}
        with ThreadPoolExecutor(10) as pool:
            for key, out in zip(
                tasks,
                pool.map(lambda t, fn=worker: fn(*t), tasks.values()),
                strict=True,
            ):
                rows[key] = out
                if len(rows) % 100 == 0:
                    print(group, len(rows), flush=True)
        require(rows.keys() == {p.stem for p in d.glob("*.zip")}, group)
        if group == "v249":
            require(all(v["answers"] == truth[k] for k, v in rows.items()), "joint")
            payload = rows
            results["joint"] = probe249.count(
                {k: v["answers"] for k, v in rows.items()}
            )
        else:
            payload = {"meta": meta, "registry": PIN, "rows": rows}
            require(
                all("unknown" not in v and v["different"] == [] for v in rows.values()),
                "rule",
            )
            results["targeted"] = score(
                {k: [v["answer"], v["witness"], v["archive"]] for k, v in rows.items()},
                payload,
            )
        if not audit:
            dump(d / "results.json", payload)
        require(read((d / "results.json").read_bytes()) == payload, "replay")
    require(meta == stamp(), "changed tools")
    out = {"meta": meta, "models": dict(stats), "results": results}
    if not audit:
        dump(root / "summary.json", out)
    require(read((root / "summary.json").read_bytes()) == out, "summary")
    print(out)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]).resolve(), "--audit" in sys.argv)
