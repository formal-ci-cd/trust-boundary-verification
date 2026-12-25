"""A single publish, no competing same-name object, two alternative receiving jobs."""

import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from design411 import PILOT, D, cases, encode, registration, sha

sys.path.insert(0, str(D.parent / "v375"))
from run375 import need, original, read, run

BIN = "1818d8d5b0a4aad553493091694ea4e9083ec869fdd4522fa58b386d52d513c4"
SOLVER = "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f"


def questions(raw, m, k):
    names = [
        "no_pr_artifact_boundary",
        "no_pr_object_restored",
        "no_boundary_outcome_saved_entry_branch",
        "no_boundary_outcome_sent_entry_branch",
    ]
    props = {n: m["properties"][n] for n in names}
    base, sep, tail = raw.partition(b"CTLSPEC NAME ")
    need(
        sep
        and all(l.startswith(sep) for l in (sep + tail).splitlines())
        and all(
            raw.count(f"CTLSPEC NAME {n} := {q};\n".encode()) == 1
            for n, q in props.items()
        ),
        "model",
    )
    jobs = m["ir"]["jobs"]
    [o] = m["objects"]
    need(
        len(jobs) == 4
        and jobs[o["job"]]["id"] == "publish"
        and o["name"] == "report"
        and not o["cache"],
        "unique source",
    )
    paths = {}
    for r in m["object_receipts"]:
        j = jobs[r["job"]]
        need(j["run"] == 1 and r["object"] == o["id"] and r["step"] == 0, "receipt")
        paths[j["id"]] = r["received"] + "_pr_restored"
    need(len(m["object_receipts"]) == len(paths) == 2, "two paths")
    need(
        "".join(
            next(j for j in jobs if j["id"] == n)["permissions"]["contents"][0]
            for n in ("onsuccess", "onfailure")
        )
        == k.split("-")[2],
        "rights",
    )
    need(
        [n["code"] for n in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        m["ir"]["diagnostics"],
    )
    s, f = paths["onsuccess"], paths["onfailure"]
    extras = {
        "success": s,
        "failure": f,
        "none": "!pr_object_restored",
        "write": "pr_artifact_boundary",
        "read": "(pr_object_restored & !pr_artifact_boundary)",
    }
    # 'read' denotes an actual receipt without a contents privilege gain. 'none' is separate.
    defs = "DEFINE\n" + "".join(
        f"  end411_{n} := boundary_outcome_end & {v};\n" for n, v in extras.items()
    )
    defs += f"  joint411 := {s} & {f};\n"
    props["joint"] = "AG !joint411"
    for phase in ("saved", "sent"):
        at = "boundary_outcome_" + phase
        for label, targets in {
            "success": ["success"],
            "failure": ["failure"],
            "none": ["none"],
            "both": ["success", "failure"],
            "triple": ["success", "failure", "none"],
            "write_none": ["write", "none"],
            "write_read": ["write", "read"],
        }.items():
            conj = f"{at}"
            for target in targets:
                conj = f"({conj} & EF end411_{target})"
            props[phase + "_" + label] = f"AG !(!{at} & EX {conj})"
    need(len(props) == len(set(props.values())) == 19, "questions")
    return base + defs.encode() + b"CTLSPEC FALSE;\n" + "".join(
        f"CTLSPEC {v};\n" for v in props.values()
    ).encode(), props


def check(out, group):
    need(
        out["tools"] == [BIN, SOLVER]
        and out["registration"] == sha(encode(registration())),
        "pin",
    )
    wanted = {k: q for k, y, q in cases() if (k in PILOT) == (group == "pilot")}
    need(out["rows"].keys() == wanted.keys(), "coverage")
    for k, value in out["rows"].items():
        need(
            encode(value["answers"]) == encode(wanted[k]),
            (k, value["answers"], wanted[k]),
        )
        need(
            all(
                len(bytes.fromhex(value[n])) == 32
                for n in ("model", "map", "probe", "log")
            ),
            "fingerprints",
        )
    need(len({r["model"] for r in out["rows"].values()}) == len(wanted), "distinct")
    print(group, len(wanted), flush=True)


def main(root, b, group, audit):
    def tools():
        return [sha(t.read_bytes()) for t in (b, Path(shutil.which("NuSMV")))]

    need(tools() == [BIN, SOLVER] and group in ("pilot", "rest"), "tools")
    if group == "rest":
        check(read((root / "pilot/results.json").read_bytes()), "pilot")
    d = root / group
    if not audit:
        d.mkdir()

    def one(item):
        k, y, q = item
        wd = d / k
        raw, meta = original(wd, b, y, audit)
        m = read(meta)
        text, p = questions(raw, m, k)
        need(p.keys() == q.keys(), "spec")
        rec = run(wd / "probe", text, p, q, m, 180, audit)
        need(not rec.get("unknown"), (k, rec))
        return k, {
            "model": sha(raw),
            "map": sha(meta),
            "probe": sha(text),
            "log": rec["log"],
            "answers": rec["answers"],
        }

    with ThreadPoolExecutor(4) as pool:
        rows = dict(
            pool.map(one, [c for c in cases() if (c[0] in PILOT) == (group == "pilot")])
        )
    out = {"registration": sha(encode(registration())), "tools": tools(), "rows": rows}
    path = d / "results.json"
    if not audit:
        with path.open("xb") as f:
            f.write(encode(out))
    need(path.read_bytes() == encode(out), "readback")
    check(out, group)


if __name__ == "__main__":
    need((D / "expected.json").read_bytes() == encode(registration()), "registration")
    if len(sys.argv) > 1:
        resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
        main(
            Path(sys.argv[1]),
            Path(sys.argv[2]).resolve(),
            sys.argv[3],
            "--audit" in sys.argv,
        )
    else:
        results = []
        for group in ("pilot", "rest"):
            obj = read((D / (group + ".json")).read_bytes())
            check(obj, group)
            results.extend(obj["rows"].values())
        need(len({r["model"] for r in results}) == 64, "all models")
        print({k: sum(v["answers"][k] for v in results) for k in results[0]["answers"]})
