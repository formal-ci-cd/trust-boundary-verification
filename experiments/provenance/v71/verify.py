"""Verify the public counts. Optionally verify and extract the pinned private dataset."""

import argparse, re, tarfile, shutil
from pathlib import Path
from roots import read, check, digest, OLD

V = Path(__file__).resolve().parent


def public():
    lock = read(V / "lock.json")
    for path, key in [
        ("comparison.json", "summary.json"),
        ("metrics.json", "metrics-final.json"),
    ]:
        check(digest(V / path) == lock["entries"][key], path)
    result = read(V / "comparison.json")
    detail = read(V / "metrics.json")
    check(
        result["before"] == OLD
        and detail["paired_summary"] == digest(V / "comparison.json"),
        "before",
    )
    check(
        result["inputs"] == detail["roots"] == 1000
        and detail["unique_contents"]["primary"] == 998,
        "fixed cohort",
    )
    for mode, num in [("base", 936), ("pinned", 952), ("snapshot", 971)]:
        s = result["stages"][mode]
        check(
            s["counts"]["flat"] == num
            and s["counts"]["rejected"] == 1000 - num
            and s["prior_flat"] == {"unchanged": 936},
            "accepted",
        )
        check(
            sum(s["old_rejections"].values()) == 64
            and sum(v for k, v in s["old_rejections"].items() if k.endswith(" -> flat"))
            == num - 936,
            "changes",
        )
        calls = detail["primary_positions"][mode + "/inputs"]
        check(
            sum(calls.values()) == 1000
            and calls["absent"] == 681
            and calls["rejected"] == s["primary_direct"]["rejected"],
            "roots",
        )
        positions = detail["primary_positions"][mode + "/positions"]
        check(sum(positions.values()) == 1039, "positions")
    check(
        detail["by_discovery"]["snapshot"]
        == dict(root=319, workflow=13, composite=64, not_observed=604),
        "source scope",
    )
    check(
        detail["edges"]["workflow/roots"] == 47
        and detail["edges"]["workflow/roots_with_gap"] == 6,
        "missing",
    )
    print(
        "1000 primary workflows, 936 / 952 / 971 flattened; matched 319 + 13 + 64 inputs by syntax"
    )
    return lock


def verify(folder, lock):
    check(
        not folder.is_symlink()
        and digest(folder / "manifest.json") == lock["manifest"],
        "manifest",
    )
    files = read(folder / "manifest.json")
    check(
        len(files) == 6039 and all(files[k] == h for k, h in lock["entries"].items()),
        "index",
    )
    check(not any(f.is_symlink() for f in folder.rglob("*")), "links")
    check(
        set(files)
        == {str(f.relative_to(folder)) for f in folder.rglob("*") if f.is_file()}
        - {"manifest.json"},
        "inventory",
    )
    for key, val in files.items():
        check(digest(folder / key) == val, key)
    print("verified", len(files), "files")


def extract(archive, folder, lock):
    check(digest(archive) == lock["archive"], "archive hash")
    folder.mkdir()
    with tarfile.open(archive, "r:gz") as tar:
        for item in tar:
            parts = item.name.split("/")
            check(
                item.isfile()
                and len(parts) > 1
                and parts[0] == "dataset"
                and all(
                    re.fullmatch(r"[a-zA-Z0-9_.-]+", q) and q not in (".", "..")
                    for q in parts
                ),
                "member",
            )
            dest = folder.joinpath(*parts[1:])
            dest.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(item) as src, dest.open("xb") as f:
                shutil.copyfileobj(src, f)
    verify(folder, lock)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", type=Path)
    parser.add_argument("--extract", type=Path)
    args = parser.parse_args()
    lock = public()
    if args.extract:
        if not args.dataset:
            parser.error("use --dataset NEW_DIRECTORY")
        extract(args.extract, args.dataset, lock)
    elif args.dataset:
        verify(args.dataset, lock)
