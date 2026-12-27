"""Reproduce controls from known local fixture generators, without executing YAML."""

import subprocess
import sys
from pathlib import Path

from query573 import D, V, digest, encode, inspect, need, query, read_file

sys.path.insert(0, str(V / "v570"))
from counter570 import fixture


def controls():
    xor = read_file(D / "xor.json")
    inv = read_file(D / "inventory.json")
    triple = {
        **xor,
        "columns": [*xor["columns"], "/workspace/out/c.txt"],
        "patterns": ["011", "101", "110"],
    }
    return {
        "xor": ("xor-ab", xor),
        "both": ("all-ab", {**xor, "patterns": ["11"]}),
        "independent": ("xor-ab", {**xor, "patterns": ["01", "10", "11"]}),
        "mixed": ("xor-a", xor),
        "missing": ("a-ab", xor),
        "none": ("a-ab", {**xor, "patterns": ["01"]}),
        "blocked": ("xor-ab", {**xor, "patterns": ["00", "10"]}),
        "triple": ("triple", triple),
        "inventory": ("inventory", inv),
        "named": (
            "inventory",
            {**inv, "columns": inv["columns"][:1], "patterns": ["0", "1"]},
        ),
    }


def files(name):
    if name == "inventory":
        return {
            x: (V / "v561" / x).read_bytes()
            for x in ("source.yml", "reader.yml", "settings.json")
        }
    if name == "triple":
        data = fixture("xor", "ab", True)
        source = data["source.yml"].replace(
            b'("a",) if int(os.environ["GITHUB_RUN_ID"]) % 2 == 0 else ("b",)',
            b'(("b","c"),("a","c"),("a","b"))[int(os.environ["GITHUB_RUN_ID"]) % 3]',
        )
        need(source != data["source.yml"], "triple generator")
        data["source.yml"] = source + b"      - run: cat out/c.txt\n"
        return data
    case, gate = name.split("-")
    return fixture(case, gate, True)


def invalid(m):
    spec = read_file(D / "xor.json")
    edits = [
        {"patterns": x}
        for x in ([], ["10", "10"], ["10", "2x"], ["0"], [True], ["10", 1], "10")
    ]
    edits += [
        {"columns": [c, spec["columns"][1]]}
        for c in (
            "object_0",
            "object_receipt_0",
            "file_j1_v1",
            "artifact_other_j1_0",
            "artifact_other_j0_99",
            "/workspace/not-tracked",
            "outcome_j0_s0",
            spec["columns"][1],
            "a | TRUE",
            False,
        )
    ]
    edits += [{"columns": []}, {"after": 1}, {"target": "EF TRUE"}]
    for edit in edits:
        try:
            inspect(m, {**spec, **edit})
        except ValueError:
            continue
        raise ValueError(edit)
    return len(edits)


def run(binary, out):
    out.mkdir()
    data = {"compiler": digest(binary.read_bytes()), "cases": {}}
    for case, (name, spec) in controls().items():
        src = out / ("model-" + name)
        if not src.exists():
            src.mkdir()
            for n, b in files(name).items():
                (src / n).write_bytes(b)
            with (src / "compile.log").open("xb") as log:
                subprocess.run(
                    [
                        binary,
                        "compile",
                        "source.yml",
                        "reader.yml",
                        "--scenario",
                        "settings.json",
                        "--output",
                        "pair.smv",
                    ],
                    cwd=src,
                    check=True,
                    stdout=log,
                    stderr=log,
                )
        data["cases"][case] = query(src / "pair.smv", spec, out / case)
    data["rejected"] = invalid(read_file(out / "model-xor-ab/pair.smv.map.json"))
    (out / "result.json").write_bytes(encode(data))
    return data


def check(data):
    controls_by_name = controls()
    cases = data["cases"]
    need(cases.keys() == controls_by_name.keys() and data["rejected"] == 20, "coverage")
    ref = read_file(V / "v570/result.json")["rows"]
    for case, (name, spec) in controls_by_name.items():
        r = cases[case]
        if name != "triple":
            prior = (
                read_file(V / "v561/predict.json")
                if name == "inventory"
                else ref[name + "-1"]
            )
            need(
                r["model"] == prior["model"]
                and {n: digest(content) for n, content in files(name).items()}
                == prior["inputs"],
                name,
            )
        need(r["contract"] == spec and r["rows"].keys() == set(spec["patterns"]), case)
        need(
            r["goal"]
            == ("object_receipt_0" if name == "inventory" else "pr_artifact_boundary"),
            case,
        )
        generated = r["generated"]
        need(
            generated
            == {
                "exists": True,
                "goal": name != "a-ab",
                "positive": name != "a-ab",
                "negative": True,
                "blocked": name not in ("a-ab", "inventory"),
                "stuck": name not in ("a-ab", "inventory"),
            },
            case,
        )
        need(r["unconditional_reach"] is (name != "a-ab"), case)
        need(r["missing"] == (["01"] if case in ("missing", "none") else []), case)
        need(r["stuck"] == (["00"] if case == "blocked" else []), case)
        need(
            r["conditional_reach"]
            is (None if r["missing"] or r["stuck"] else case not in ("xor", "triple")),
            case,
        )
        fields = {"exists", "goal", "positive", "negative", "blocked", "stuck"}
        need(
            r["union"].keys() == fields
            and all(t.keys() == fields for t in r["rows"].values()),
            case,
        )
        for f in r["union"]:
            need(r["union"][f] is any(t[f] for t in r["rows"].values()), case)
        for mask, t in r["rows"].items():
            present = mask not in r["missing"]
            blocked = mask in r["stuck"]
            need(
                t["exists"] is present
                and t["blocked"] is blocked
                and t["stuck"] is blocked,
                (case, mask),
            )
            success = (
                "1" in mask
                if name == "inventory"
                else mask[0] == "1"
                if name == "xor-a"
                else "0" not in mask
            )
            yes = present and (success or case == "named")
            no = present and not success
            need(
                t["goal"] is yes and t["positive"] is yes and t["negative"] is no,
                (case, mask),
            )
    observations = read_file(V / "v561/observed.json")
    need([o["choice"] for o in observations] == list(range(8)), "v561")
    for obs in observations:
        mask = "".join(str(int(f in obs["inventory"])) for f in ("a.txt", "z.txt"))
        row = cases["inventory"]["rows"][mask]
        need(
            row["positive"] is obs["receipt"] and row["negative"] is not obs["receipt"],
            mask,
        )
    print("10 contracts, 20 invalid inputs, 8 receipt observations OK")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        verify = read_file(D / "result.json")
    else:
        verify = run(*(Path(x).resolve() for x in sys.argv[1:]))
    check(verify)
