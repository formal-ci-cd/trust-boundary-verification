"""Bind the two writers to the single receiver, compare the two finite models."""

import sys
import tempfile
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from atomic import V, dump, fixtures, frozen, micro, plan, require, sha

sys.path.insert(0, str(V / "v187"))
from evaluate import parse, read, run
from trace165 import witness

PIN = "7de657f6e3958e6855042d2336b8679d230727190515bedb0ff5c327122ed73d"


def probes(text, m, r):
    require([j["id"] for j in m["ir"]["jobs"]] == ["a", "b", "receive"], "jobs")
    require(
        [d["code"] for d in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        "coverage",
    )
    v = r["args"]
    base = text.partition("CTLSPEC NAME ")[0] + "TRANS cancel_job = 0\n"
    defs = []
    deterministic = []
    ids = {}
    for j, tag in enumerate("ab"):
        [o] = [x for x in m["objects"] if x["job"] == j and x["step"] == 1]
        [rec] = [
            x
            for x in m["object_receipts"]
            if x["job"] == 2 and x["step"] == 0 and x["object"] == o["id"]
        ]
        h = m["run_pair"]["object_restorations"][rec["received"]]
        defs.append(f"  got_{tag} := {h};")
        ids[tag] = o["id"]
        symbol = f"artifact_delete_j{j}_s1"
        require((symbol in m["variables"]) == v[j + 2], "delete pin")
        if v[j + 2]:
            deterministic.append("TRANS " + symbol)
    for fixed in (0, 1):
        for kind in ("atomic", "split", "rust"):
            if kind == "rust":
                model = base + "DEFINE\n" + "\n".join(defs) + "\n"
                if fixed:
                    model += "\n".join(deterministic) + "\n"
            else:
                model = micro(v, kind == "split", fixed)
            spec = {"a": "AG !got_a", "b": "AG !got_b"}
            model += "CTLSPEC FALSE;\n" + "".join(
                f"CTLSPEC {s};\n" for s in spec.values()
            )
            yield kind + str(fixed), model, spec, ids


def one(d, b, k, r, audit):
    p = d / (k + ".zip")
    build = [
        b,
        "compile",
        "source.yml",
        "reader.yml",
        "--scenario",
        "settings.json",
        "--trace-run-pair",
        "0:1",
        "--trace-pr-placement",
        "objects",
        "--output",
        "pair.smv",
    ]

    def command(key):
        return ["NuSMV", "-dynamic", "-ctt", key + ".smv"]

    if not audit:
        with tempfile.TemporaryDirectory(dir=d) as tmp:
            wd = Path(tmp)
            for n, blob in fixtures(r["args"]).items():
                (wd / n).write_bytes(blob)
            tasks = {"build": run(build, wd, "build")}
            if tasks["build"]["code"] == 0:
                for key, text, _, _ in probes(
                    (wd / "pair.smv").read_text(),
                    read((wd / "pair.smv.map.json").read_bytes()),
                    r,
                ):
                    (wd / (key + ".smv")).write_text(text)
                    tasks[key] = run(command(key), wd, key)
            dump(wd / "rc.json", tasks)
            with zipfile.ZipFile(
                p, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=2
            ) as z:
                for path in wd.iterdir():
                    z.write(path, path.name)
    with zipfile.ZipFile(p) as z:
        for n, h in r["inputs"].items():
            require(sha(z.read(n)) == h, k)
        rc = read(z.read("rc.json"))
        require(rc["build"]["cmd"] == list(map(str, build)), "compile")
        out = {"archive": sha(p.read_bytes()), "unknown": {}, "answers": {}}
        if rc["build"]["code"] != 0:
            out["unknown"]["build"] = "failed"
            return out
        m = read(z.read("pair.smv.map.json"))
        for key, text, spec, ids in probes(z.read("pair.smv").decode(), m, r):
            require(
                text.encode() == z.read(key + ".smv")
                and rc[key]["cmd"] == command(key),
                "probe",
            )
            if rc[key]["code"] != 0:
                out["unknown"][key] = str(rc[key]["code"])
                continue
            try:
                a, blocks = parse(z.read(key + ".log").decode(), {"properties": spec})
                if key.startswith("rust"):
                    for name, ok in a.items():
                        if ok:
                            [hit] = witness(blocks[name], m, name)
                            require(hit[1] == ids[name], "identity")
                out["answers"][key] = sorted(tag for tag, val in a.items() if val)
            except (KeyError, ValueError) as err:
                out["unknown"][key] = str(err)
    return out


def summary(ref, rows):
    require(ref.keys() == rows.keys(), "keys")
    result = {"miss": {}, "unknown": {}}
    for bit in "01":
        counter = Counter()
        more = {}
        for k, r in ref.items():
            if rows[k]["unknown"]:
                result["unknown"][k] = rows[k]["unknown"]
                continue
            a = rows[k]["answers"]
            for which in ("rust", "atomic", "split"):
                label = which + bit
                expected = sorted(r["paths"][label.replace("rust", "atomic")])
                if a[label] != expected:
                    result["miss"][k + "-" + label] = [a[label], expected]
            small, large = set(a["rust" + bit]), set(a["split" + bit])
            counter["n"] += 1
            counter["lost"] += bool(small - large)
            counter["gain"] += bool(large - small)
            counter["any_gain"] += not small and bool(large)
            if large - small:
                more[k] = sorted(large - small)
        result[bit] = {"counts": counter, "gain": more}
    return result


def main(d, b, audit):
    if not audit:
        d.mkdir()
    ref = plan()
    require(sha(frozen(ref)) == PIN, "plan")
    with ThreadPoolExecutor(4) as pool:
        rows = dict(
            zip(ref, pool.map(lambda k: one(d, b, k, ref[k], audit), ref), strict=True)
        )
    result = summary(ref, rows)
    for name, data in [("rows", rows), ("results", result)]:
        p = d / (name + ".json")
        if not audit:
            dump(p, data)
        require(read(p.read_bytes()) == data, name)
    print(
        result["0"]["counts"],
        result["1"]["counts"],
        len(result["miss"]),
        len(result["unknown"]),
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]).resolve(), "--audit" in sys.argv)
