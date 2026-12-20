"""Export a single root and its auxiliary files as inert text, never as a workflow."""

import argparse
from pathlib import Path
import re
from roots import check, read, write, digest
from verify import public


def export(dataset, key, out):
    check(bool(re.fullmatch(r"(dev|confirm)-[0-9]{3}", key)), "case ID")
    lock = public()
    check(digest(dataset / "manifest.json") == lock["manifest"], "manifest")
    files = read(dataset / "manifest.json")

    def checked(name):
        check(digest(dataset / name) == files[name], name)
        return read(dataset / name)

    graph = checked("resolved.json")[key]
    support = [r for r in checked("resolved-support.json") if r["root"] == key]
    out.mkdir()

    def copy(h, where):
        check(re.fullmatch("[a-f0-9]{64}", h), "digest")
        src = dataset / "blobs" / h
        check(digest(src) == h == files["blobs/" + h], "contents")
        with (out / where).open("xb") as f:
            f.write(src.read_bytes())

    for i, n in enumerate(graph["nodes"]):
        n["view"] = "primary.yml.txt" if not i else f"{n['kind']}-{i}.yml.txt"
        copy(n["sha"], n["view"])
    for i, e in enumerate(graph["edges"]):
        if "auxiliary" in e:
            e["view"] = f"dockerfile-{i}.txt"
            copy(e["auxiliary"]["sha"], e["view"])
    for i, row in enumerate(support):
        if row["status"] == "ok":
            row["view"] = f"support-{i}.txt"
            copy(row["sha"], row["view"])
    write(
        out / "case.json",
        dict(key=key, results=checked("cases.json")[key], **graph, support=support),
    )
    print(key, len(graph["nodes"]) - 1, "dependency nodes", out)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("dataset", type=Path)
    p.add_argument("key")
    p.add_argument("out", type=Path)
    a = p.parse_args()
    export(a.dataset, a.key, a.out)
