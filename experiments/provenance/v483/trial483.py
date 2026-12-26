"""Check receiver dependencies on harmless two-report inputs. Keep unsupported or incomplete cases apart."""

import gzip
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / v) for v in ("v481", "v482", "v467")]
from inputs481 import PILOT_IDS, TOTAL, at, encode, index, inputs, key, sha
from measure467 import TOOLS, bits, read, require, run_process

REG = D / "expected.json.gz"


def signature(y):
    return sha(encode({n: sha(v) for n, v in y.items()}))


def design():
    from check482 import predict as independent
    from forecast481 import predict

    predictions = {}
    hashes = set()
    pilot = set(PILOT_IDS)
    for i in range(TOTAL):
        a = at(i)
        name = key(*a)
        expected = predict(*a)
        other = independent(*a)
        require(
            index(*a) == i
            and len(expected) == 39
            and set(expected) <= set("01")
            and expected == other,
            (name, expected, other),
        )
        y = inputs(*a)
        sig = signature(y)
        hashes.add(sig)
        predictions[name] = [i, i in pilot, sig, expected]
    require(
        len(hashes) == len(predictions) == TOTAL == 1440
        and len(pilot) == 90
        and pilot <= set(range(TOTAL)),
        "scope",
    )
    return {
        "rows": predictions,
        "tools": TOOLS,
        "sources": {
            f.name: sha(f.read_bytes())
            for f in (
                V / "v481/inputs481.py",
                V / "v481/forecast481.py",
                V / "v482/check482.py",
                V / "v467/measure467.py",
                D / "plan.md",
            )
        },
    }


def registered():
    raw = gzip.decompress(REG.read_bytes())
    expected = design()
    require(raw == encode(expected), "frozen")
    return expected["rows"]


def case(root, b, i, audit):
    a = at(i)
    d = root / key(*a)
    y = inputs(*a)
    if not audit:
        d.mkdir()
        for n, v in y.items():
            (d / n).write_bytes(v)
    require(all((d / n).read_bytes() == v for n, v in y.items()), i)
    row = {"source": signature(y)}

    def call(n, cmd, limit):
        path = d / (n + ".json")
        log = d / (n + ".log")
        if not audit:
            with path.open("xb") as out:
                out.write(encode([cmd, run_process(cmd, d, log, limit=limit)]))
        args, obs = read(path.read_bytes())
        require(cmd == args and sha(log.read_bytes()) == obs["log"], (i, n))
        row[n] = obs["log"]
        if obs["timeout"] or obs["exit"]:
            row["unknown"] = n + ("-timeout" if obs["timeout"] else "-exit")
            return False
        return True

    if not call(
        "compile",
        [
            str(b),
            "compile",
            "source.yml",
            "reader.yml",
            "--scenario",
            "settings.json",
            "--compare-initial-outcomes",
            "--exact-receipt-outcomes",
            "--output",
            "pair.smv",
        ],
        None,
    ):
        return row
    raw = (d / "pair.smv").read_bytes()
    meta = (d / "pair.smv.map.json").read_bytes()
    m = read(meta)
    row.update(
        model=sha(raw),
        mapping=sha(meta),
        diagnostics=[x["code"] for x in m["ir"]["diagnostics"]],
    )
    require([j["id"] for j in m["ir"]["jobs"]] == ["a", "b", "receive0", "receive1"], i)
    require(
        [(o["job"], o["step"], o["name"]) for o in m["objects"]]
        == [(0, 1, "report-a"), (1, 1, "report-b")],
        i,
    )
    slots = [(x["job"], x["step"], x["object"]) for x in m["object_receipts"]]
    require(
        sorted(slots)
        == [
            (2 + j, 0, "object_" + str("ab".index(name))) for j, name in enumerate(a[5])
        ],
        (i, slots),
    )
    if not call(
        "verify",
        [
            str(b),
            "verify",
            "pair.smv",
            "--answers-only",
            "--job-order",
            "--monolithic",
            "--timeout",
            "180",
            "--log",
            "solver.log",
        ],
        210,
    ):
        return row
    r = read((d / "verify.log").read_bytes())
    log = (d / "solver.log").read_bytes()
    require(
        b"No deadlock state exists" in log
        and r["initial_states_nonempty"]
        is r["ctl_initial_states_nonempty"]
        is r["answers_only"]
        is True
        and not r["witnesses"]
        and r["status"] == "completed-with-unknown-coverage",
        i,
    )
    require(
        sorted(p["expression"] for p in r["properties"])
        == sorted(m["properties"].values()),
        i,
    )
    row.update(solver=sha(log), answers=bits(m, r, 2), queries=len(r["properties"]))
    return row


def subset(g):
    require(g in ("pilot", "rest"), g)
    return [i for i in range(TOTAL) if (i in PILOT_IDS) == (g == "pilot")]


def score(g, doc, registered_rows):
    require(
        doc["tools"] == TOOLS
        and doc["registration"] == sha(REG.read_bytes())
        and doc["rows"].keys() == {key(*at(i)) for i in subset(g)},
        g,
    )
    counts = Counter()
    issues = []
    for k, r in doc["rows"].items():
        _, _, sig, q = registered_rows[k]
        require(
            r["source"] == sig
            and all(len(bytes.fromhex(r[n])) == 32 for n in ("source", "compile")),
            k,
        )
        if "unknown" in r:
            require("answers" not in r, k)
            counts[r["unknown"]] += 1
            issues.append([k, r["unknown"]])
            continue
        require(
            all(
                len(bytes.fromhex(r[n])) == 32
                for n in ("model", "mapping", "verify", "solver")
            ),
            k,
        )
        x = r["answers"]
        require(len(x) == 39 and set(x) <= set("01") and r["queries"] >= 67, k)
        if r["diagnostics"] != ["cache-inventory-closed"]:
            issues.append([k, r["diagnostics"]])
        diff = [i for i in range(39) if x[i] != q[i]]
        if diff:
            issues.append([k, diff])
        counts.update(complete=1, queries=r["queries"], different=len(diff))
        counts[x[:3]] += 1
    print(g, counts, len(issues), issues[:4], flush=True)
    return issues


def load(path):
    return read(gzip.decompress(path.read_bytes()))


def main(root, b, g, audit):
    reg = registered()
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def tools():
        return [sha(t.read_bytes()) for t in (b, Path(shutil.which("NuSMV")))]

    require(tools() == TOOLS, "executables")
    if g == "rest":
        require(not score("pilot", load(root / "pilot.json.gz"), reg), "pilot")
    stage = root / g
    if not audit:
        stage.mkdir()
    with ThreadPoolExecutor(4) as pool:
        ix = subset(g)
        rows = dict(
            zip(
                (key(*at(i)) for i in ix),
                pool.map(lambda i: case(stage, b, i, audit), ix),
                strict=True,
            )
        )
    doc = {"rows": rows, "registration": sha(REG.read_bytes()), "tools": tools()}
    path = root / (g + ".json.gz")
    if not audit:
        with path.open("xb") as f:
            f.write(gzip.compress(encode(doc), mtime=0))
    require(load(path) == doc, g)
    require(not score(g, doc, reg), "different or incomplete")


if __name__ == "__main__":
    if sys.argv[1:] == ["--register"]:
        doc = design()
        print(Counter(x[3][:3] for x in doc["rows"].values()))
        with REG.open("xb") as out:
            out.write(gzip.compress(encode(doc), mtime=0))
        print(sha(REG.read_bytes()))
    elif len(sys.argv) == 1:
        reg = registered()
        for g in ("pilot", "rest"):
            require(not score(g, load(D / (g + ".json.gz")), reg), g)
    else:
        root, b, g, *flags = sys.argv[1:]
        require(flags in ([], ["--audit"]), "flags")
        main(Path(root), Path(b).resolve(), g, bool(flags))
