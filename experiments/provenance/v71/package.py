"""Package the local research dataset without VCS credentials, author tables or executables."""

import argparse, collections, csv, shutil, re, tarfile
from pathlib import Path
from roots import check, read, write, digest, OLD, PIN
from graph import DIRECT, collect
from sources import Store
from support import collect as support

HEX = re.compile(r"[0-9a-f]{64}")


def refs(c):
    labels = set()
    for e in c["edges"]:
        if (
            e["kind"] == "action"
            and "@" in e["ref"]
            and e["ref"].split("@")[0].lower() in DIRECT
        ):
            labels.add("root" if e["src"] == 0 else c["nodes"][e["src"]]["kind"])
    return labels


def roll(cases, arms, raw):
    extra = collections.defaultdict(list)
    for row in raw:
        extra[row["root"]].append(row)
    for k, c in sorted(cases.items()):
        n = c["nodes"][0]
        kind = refs(c)
        edges = c["edges"]
        yield dict(
            key=k,
            repository=n["repo"],
            commit=n["commit"],
            workflow=n["path"],
            sha256=n["sha"],
            direct=int("root" in kind),
            via_workflow=int("workflow" in kind),
            via_composite=int("action" in kind),
            workflow_files=sum(q["kind"] == "workflow" for q in c["nodes"][1:]),
            action_definitions=sum(q["kind"] == "action" for q in c["nodes"][1:]),
            workflow_gaps=sum(
                e["kind"] == "workflow" and e["status"] != "ok" for e in edges
            ),
            action_gaps=sum(
                e["kind"] == "action"
                and e["status"] not in ("ok", "container", "dockerfile-only")
                for e in edges
            ),
            support_candidates=len(extra[k]),
            support_found=sum(q["status"] == "ok" for q in extra[k]),
            **{m: r.get("error", r["status"]) for m, r in arms[k].items()},
        )


def bundle(store, baseline, outputs, d):
    d.mkdir()
    for name in (
        "roots.json",
        "workflows.json",
        "resolved.json",
        "resolved-support.json",
        "metrics-final.json",
    ):
        shutil.copyfile(store / name, d / name)
    for name in ("blobs", "requests", "refs"):
        (d / name).mkdir()
        for p in (store / name).iterdir():
            check(
                not p.is_symlink()
                and p.is_file()
                and bool(
                    HEX.fullmatch(
                        p.name if name == "blobs" else p.name.removesuffix(".json")
                    )
                ),
                "store",
            )
            if name == "blobs":
                check(p.name == digest(p), "blob")
            shutil.copyfile(p, d / name / p.name)
    for part, (src, pin) in PIN.items():
        check(digest(outputs / src) == pin, "selection")
        shutil.copyfile(outputs / src, d / (part + ".json"))
    for name in ("cases", "summary"):
        shutil.copyfile(store / "build/paired" / (name + ".json"), d / (name + ".json"))
    for name in ("base/records.json", "table/local.json"):
        f = d / "baseline" / name
        f.parent.mkdir(parents=True)
        shutil.copyfile(baseline / name, f)
    allroots = read(d / "roots.json")
    for key, n in allroots.items():
        check(
            re.fullmatch(r"(dev|confirm)-[0-9]{3}", key) and HEX.fullmatch(n["sha"]),
            "root path",
        )
        folder = d / "baseline/base" / key
        folder.mkdir()
        shutil.copyfile(d / "blobs" / n["sha"], folder / "input.yml")
    rows = list(
        roll(
            read(d / "resolved.json"),
            read(d / "cases.json"),
            read(d / "resolved-support.json"),
        )
    )
    with (d / "index.csv").open("x", encoding="utf-8", newline="") as f:
        q = csv.DictWriter(f, fieldnames=rows[0])
        q.writeheader()
        q.writerows(rows)
    write(
        d / "manifest.json",
        {str(p.relative_to(d)): digest(p) for p in sorted(d.rglob("*")) if p.is_file()},
    )


def audit(d):
    manifest = read(d / "manifest.json")
    check(not any(p.is_symlink() for p in d.rglob("*")), "symlink")
    check(
        set(manifest)
        == {str(p.relative_to(d)) for p in d.rglob("*") if p.is_file()}
        - {"manifest.json"},
        "files",
    )
    for name, h in manifest.items():
        check(digest(d / name) == h, "hash " + name)
    check(digest(d / "baseline/base/records.json") == OLD, "baseline")
    roots = read(d / "roots.json")
    for part, (_, h) in PIN.items():
        check(digest(d / (part + ".json")) == h, "selection hash")
        for i, s in enumerate(read(d / (part + ".json"))["sample"]):
            from roots import rank

            n = roots[f"{part}-{i:03}"]
            check(rank(n["repo"]) == s["rank"] and s["sha256"] == n["sha"], "selection")
    check(
        len(roots) == 1000 and len({n["repo"] for n in roots.values()}) == 1000, "count"
    )
    st = Store(d, offline=True)
    for name, full in (("workflows", False), ("resolved", True)):
        graph = collect(st, roots, d / "baseline", full, 5)
        check(graph == read(d / (name + ".json")), "graph")
    rows = support(st, graph)
    check(rows == read(d / "resolved-support.json"), "scripts")
    expected = list(roll(graph, read(d / "cases.json"), rows))
    with (d / "index.csv").open() as f:
        check(
            list(csv.DictReader(f))
            == [{k: str(v) for k, v in r.items()} for r in expected],
            "catalog",
        )
    print(
        "offline verification",
        len(manifest),
        len(expected),
        digest(d / "manifest.json"),
        flush=True,
    )


def archive(d, target):
    with tarfile.open(target, "x:gz", compresslevel=4) as tf:
        for p in sorted(d.rglob("*")):
            if not p.is_file():
                continue
            check(not p.is_symlink(), "unexpected symlink")
            info = tarfile.TarInfo("dataset/" + str(p.relative_to(d)))
            info.size = p.stat().st_size
            info.mode = 0o600
            with p.open("rb") as f:
                tf.addfile(info, f)
    print("archive", digest(target), target.stat().st_size)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("dataset", type=Path)
    p.add_argument(
        "--create", nargs=3, type=Path, metavar=("STORE", "BASELINE", "OUTPUTS")
    )
    p.add_argument("--archive", type=Path)
    a = p.parse_args()
    if a.create:
        bundle(*a.create, a.dataset)
    audit(a.dataset)
    if a.archive:
        archive(a.dataset, a.archive)
