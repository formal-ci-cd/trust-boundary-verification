"""Match the actual selected matrix row and both generations of the same workspace path."""

import copy
import shutil
import sys
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v531"))
from check531 import invoke, queries, verify_probe
from observe531 import digest, encode, need, read_file, report

TAGS = ("computed", "fallback")


def inputs():
    return {
        str(p.relative_to(D)): p.read_bytes()
        for p in [
            *sorted((D / "workflows").glob("*.yml")),
            D / "action.yml",
            D / "settings.json",
            D / "composite.json",
        ]
    }


def observe(root, repo):
    need(
        (repo / "actions/static-note/action.yml").read_bytes()
        == (D / "action.yml").read_bytes(),
        "composite",
    )
    for p in (D / "workflows").glob("*.yml"):
        need(p.read_bytes() == (repo / "workflows" / p.name).read_bytes(), p.name)
    return {tag: report(root, tag, True) for tag in TAGS}


def bind(o, m, tag):
    seen = copy.deepcopy(o)
    need(o["source"] == o["receiver"] == "success" and o["linked_by_run_id"], tag)
    [name] = [n for n in seen["jobs"] if n.startswith("build_")]
    value = name[6:]
    need(value == ("chosen" if tag == "computed" else "default"), tag)
    need(
        seen["jobs"]["plan"]["steps"][0]["conclusion"]
        == ("success" if tag == "computed" else "skipped"),
        tag,
    )
    need(
        o["markers"] == {"extra": "NOTE-Z", "note-" + value: "NOTE-Y"}
        and o["downloads"] == {"extra": name + "@1", "note-" + value: name + "@3"},
        tag,
    )
    matched = seen["jobs"].pop(name)
    need(
        [s["label"] for s in matched["steps"]]
        == [
            "Read fixed repository",
            "Publish marker",
            "Prepare NOTE-Y",
            "Store dynamic",
            "Post Read fixed repository",
        ]
        and all(x["conclusion"] == "success" for x in matched["steps"]),
        name,
    )
    # No separate runner step conclusion for the shell inside the local composite.
    # The successful inner upload is evidenced by the ID in the composite's log.
    checkout, action, write, upload, _ = matched["steps"]
    matched["steps"] = [checkout, None, action, write, upload]
    jobs = m["ir"]["jobs"]
    candidates = [(i, j) for i, j in enumerate(jobs) if j["id"].startswith("build[")]
    [(selected, j)] = [(i, j) for i, j in candidates if j["matrix"]["slot"] == value]
    [(alternate, other)] = [
        (i, j) for i, j in candidates if j["matrix"]["slot"] != value
    ]
    need(
        [s["operations"][0]["kind"] for s in j["steps"]]
        == ["Checkout", "Program", "Upload", "Program", "Upload"],
        j["id"],
    )
    seen["jobs"][j["id"]] = matched
    seen["jobs"][other["id"]] = {"status": "inactive", "steps": []}

    def alias(v):
        step = {"1": 2, "3": 4}[v.split("@")[1]]
        return f"{j['id']}@{step}"

    seen["remaining"] = [alias(v) for v in o["remaining"]]
    seen["downloads"] = {n: alias(v) for n, v in o["downloads"].items()}
    q = queries(m, seen, tag, skip_inactive=True)
    extra = [r["id"] for r in m["objects"] if r["job"] == alternate]
    need(len(extra) == 2 and selected != alternate, tag)
    q["wrong_row"] = "(" + " | ".join(extra) + ")"
    q["incorrect_skip"] = f"({q['terminal']} & pc_j{alternate} = skipped)"
    return q


def run(root, b):
    root.mkdir()
    obs = read_file(D / "observed.json")
    result = {}
    for tag in TAGS:
        d = root / tag
        (d / "workflows").mkdir(parents=True)
        for p, raw in inputs().items():
            (d / p).write_bytes(raw)
        cmd = [
            b,
            "compile",
            *[f"workflows/{tag}-{k}.yml" for k in ("source", "reader")],
            "--scenario",
            "settings.json",
            "--composite-sources",
            "composite.json",
            "--output",
            "pair.smv",
        ]
        need(not invoke(d, cmd, "compile"), d)
        m = read_file(d / "pair.smv.map.json")
        q = bind(obs[tag], m, tag)
        result[tag] = verify_probe(
            d,
            b,
            tag,
            m,
            (d / "pair.smv").read_bytes(),
            q,
            read_file(d / "settings.json"),
            True,
            [(v["code"], v["message"]) for v in m["ir"]["diagnostics"]],
        )
    doc = {
        "compiler": digest(b.read_bytes()),
        "solver": digest(Path(shutil.which("NuSMV")).read_bytes()),
        "definitions": {n: digest(v) for n, v in inputs().items()},
        "observations_sha": digest((D / "observed.json").read_bytes()),
        "rows": result,
    }
    (root / "records.json").write_bytes(encode(doc))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--observe"]:
        sys.stdout.buffer.write(encode(observe(*map(Path, sys.argv[2:]))))
    else:
        work, b = map(Path, sys.argv[1:])
        run(work, b.resolve())
