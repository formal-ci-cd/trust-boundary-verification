"""Pair three full waits with each pre-registered parallel model and its BDD evidence."""

import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v346"))
import parallel346 as p
from reference347 import digest, encode, inputs
from trial338 import dump, original, read, require

KINDS = ("wait-all", "wait", "implicit")


def variants(key):
    y = inputs(key)
    front, children = y["source.yml"].decode().split("      - parallel:\n")
    parts = children.split("          - uses: ")[1:]
    require(len(parts) == len(key.split("-")[0]), "layout")
    for kind in KINDS:
        names = []
        s = front
        for i, part in enumerate(parts):
            names.append(f"upload{i}")
            s += "      - uses: " + part.splitlines()[0] + "\n"
            s += "        background: true\n"
            if kind == "wait":
                s += "        id: " + names[-1] + "\n"
            for line in part.splitlines()[1:]:
                require(line.startswith("            "), "indent")
                s += line[4:] + "\n"
        if kind == "wait":
            s += "      - wait: [" + ", ".join(reversed(names)) + "]\n"
        if kind == "wait-all":
            s += "      - wait-all:\n"
        yield kind, {**y, "source.yml": s.encode()}


def one(root, binary, key, registration, audit):
    row = p.one(root, binary, key, registration, audit)
    reference = (root / key / "source/pair.smv").read_bytes()
    require(digest(reference) == row[1], "baseline")
    count = len(key.split("-")[0])
    record = {}
    for kind, files in variants(key):
        raw, mapping = original(root / key / kind, binary, files, audit)
        require(raw == reference, f"different SMV: {key} {kind}")
        m = read(mapping)
        children = m["ir"]["jobs"][0]["steps"][1:]
        require(len(children) == count, "arity")
        join = {"kind": kind}
        if kind != "implicit":
            join["step"] = count + 1
        for i, child in enumerate(children):
            require(
                child["parallel"] == {"first": 1, "count": count, "join": join}
                and child["source"].endswith(f".steps[{i + 1}]")
                and (kind != "wait" or child["id"] == f"upload{i}"),
                "position",
            )
        require(
            [d["code"] for d in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
            "diagnostics",
        )
        record[kind] = [digest(files["source.yml"]), digest(mapping), digest(raw)]
    return row, record


def check(observations, reg):
    p.check({k: v for k, v in observations.items() if k != "forms"}, reg)
    archived = read((V / "v346/results.json").read_bytes())
    require(observations["forms"].keys() == reg.keys(), "inventory")
    for k, row in observations["rows"].items():
        require(row[0] == archived["rows"][k][0], "different decision")
        forms = observations["forms"][k]
        require(set(forms) == set(KINDS), "forms")
        for kind, y in variants(k):
            src, mapping, smv = forms[kind]
            require(
                src == digest(y["source.yml"])
                and smv == row[1]
                and len(bytes.fromhex(mapping)) == 32,
                "evidence",
            )
        require(
            len({entry[1] for entry in forms.values()} | {row[2]}) == 4, "position maps"
        )
    print(
        "full waits:",
        len(reg) * len(KINDS),
        "byte-identical SMV; distinct origin maps",
        flush=True,
    )


def main(root, binary, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    solver = Path(shutil.which("NuSMV"))
    tool = digest(binary.read_bytes())
    require(digest(solver.read_bytes()) == p.SOLVER, "solver")
    if not audit:
        root.mkdir()
    r = p.stimuli()
    result = {"rows": {}, "forms": {}, "pin": p.PIN, "binary": tool, "solver": p.SOLVER}

    def task(k):
        return one(root, binary, k, r[k], audit)

    for pilot in [True, False]:
        chosen = sorted(k for k in r if (k in p.PILOT) == pilot)
        with ThreadPoolExecutor(5) as pool:
            for k, (row, record) in zip(chosen, pool.map(task, chosen), strict=True):
                result["rows"][k] = row
                result["forms"][k] = record
                if len(result["rows"]) % 120 == 0:
                    print(len(result["rows"]), flush=True)
        check(result, {k: r[k] for k in result["rows"]})
    require(
        digest(solver.read_bytes()) == p.SOLVER and digest(binary.read_bytes()) == tool,
        "version",
    )
    if not audit:
        dump(root / "results.json", result)
    require(
        encode(result) == encode(read((root / "results.json").read_bytes())), "stored"
    )


if __name__ == "__main__":
    if len(sys.argv) == 1:
        check(read(Path(__file__).with_name("results.json").read_bytes()), p.stimuli())
    else:
        main(
            Path(sys.argv[1]).resolve(),
            Path(sys.argv[2]).resolve(),
            "--audit" in sys.argv,
        )
