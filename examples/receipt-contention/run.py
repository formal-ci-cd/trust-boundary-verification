"""Offline comparison of two overwrite contracts in six finite-model runs."""

import argparse
import json
import subprocess
from hashlib import sha256
from pathlib import Path

HOME = Path(__file__).resolve().parent
PRIMARY = "no_pr_artifact_boundary"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def expected(token, split):
    # Each inner tuple describes all outcomes reachable from one fixed checkpoint.
    return {
        "write_gain": token != "granted",
        "saved": {
            "granted": ["P"],
            "denied": ["GP"] if split else ["G"],
            "either": ["GP", "P"] if split else ["G", "P"],
        }[token],
        "sent": {
            "granted": ["P"],
            "denied": ["G", "P"] if split else ["G"],
            "either": ["G", "P"],
        }[token],
    }


def observe(binary, work, token, split):
    d = work / (token + ("-split" if split else "-atomic"))
    d.mkdir()
    for f in ("source.yml", "reader.yml"):
        (d / f).write_bytes((HOME / f).read_bytes())
    cfg = json.loads((HOME / "settings.json").read_bytes())
    if token != "either":
        cfg["send_write_tokens"] = token == "granted"
    cfg["split_artifact_overwrite"] = split
    (d / "settings.json").write_text(
        json.dumps(cfg, sort_keys=True, separators=(",", ":")) + "\n"
    )

    def run(name, *args):
        log = d / (name + ".json")
        with log.open("xb") as out, (d / (name + ".stderr")).open("xb") as err:
            subprocess.run([binary, *args], cwd=d, stdout=out, stderr=err, check=True)

    run(
        "compile",
        "compile",
        "source.yml",
        "reader.yml",
        "--scenario",
        "settings.json",
        "--compare-initial-outcomes",
        "--exact-receipt-outcomes",
        "--output",
        "pair.smv",
    )
    meta = json.loads((d / "pair.smv.map.json").read_bytes())
    objects = [o for o in meta["objects"] if o["name"] == "report"]
    require(
        len(objects) == 1 and objects[0]["job"] == 3 and objects[0]["step"] == 1,
        "report source",
    )
    obj = objects[0]["id"]
    require(
        sorted((r["object"], r["job"]) for r in meta["object_receipts"])
        == [(obj, 4), (obj, 5)],
        "restore sites",
    )
    require(
        [v["code"] for v in meta["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        "unexpected coverage",
    )

    def verify(tag, *flags):
        run(
            tag,
            "verify",
            "pair.smv",
            "--log",
            tag + ".log",
            "--timeout",
            "180",
            "--monolithic",
            "--job-order",
            *flags,
        )
        r = json.loads((d / (tag + ".json")).read_bytes())
        require(
            r["status"] == "completed-with-unknown-coverage"
            and r["initial_states_nonempty"]
            is r["ctl_initial_states_nonempty"]
            is True,
            tag,
        )
        return r

    full = verify("answers", "--answers-only")
    proof = verify("primary", "--property", PRIMARY, "--ag-only", "--ag-pin-actor")
    prop = meta["properties"][PRIMARY]
    predicted = {q["expression"]: q["value"] for q in full["properties"]}
    require(
        len(predicted) == len(full["properties"]) == len(meta["properties"])
        and full["answers_only"]
        and not full["witnesses"],
        "full answers",
    )
    require(
        proof["properties"] == [{"expression": prop, "value": predicted[prop]}]
        and proof["selected_properties"] == {PRIMARY: prop},
        "mode disagreement",
    )
    exists = not predicted[prop]
    require(
        len(proof["witnesses"]) == int(exists)
        and (proof.get("ag_inputs_replayed") is True) == exists,
        "evidence",
    )
    if exists:
        end = proof["witnesses"][0]["states"][-1]["values"]
        [write] = [r for r in meta["object_receipts"] if r["job"] == 5]
        require(
            end["pr_artifact_boundary"] == "TRUE"
            and end[write["received"] + "_pr_restored"] == "TRUE"
            and end["send_write_tokens"] == "FALSE",
            "actual receipt",
        )

    def endings(phase):
        p = full["deliveries"][obj][phase]
        names = {"gain": "G", "plain": "P", "missing": "M"}
        require(p["reachable"] and p["from_entry"] is not None, phase)
        return sorted(
            "".join(names[v] for v in family)
            for family in p["from_entry"]["exact_endings"]
        )

    result = {"write_gain": exists, "saved": endings("saved"), "sent": endings("sent")}
    require(result == expected(token, split), (token, split, result))
    return {
        "token": token,
        "overwrite": "split" if split else "atomic",
        **result,
        "sha256": {
            n: digest(d / n)
            for n in (
                "source.yml",
                "reader.yml",
                "settings.json",
                "pair.smv",
                "pair.smv.map.json",
            )
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("output", type=Path)
    opt = parser.parse_args()
    root = opt.output.resolve()
    binary = opt.binary.resolve(strict=True)
    root.mkdir(parents=True)
    rows = [
        observe(binary, root, t, s)
        for t in ("denied", "granted", "either")
        for s in [False, True]
    ]
    require(
        all(
            len({r["sha256"][n] for r in rows}) == 1
            for n in ("source.yml", "reader.yml")
        ),
        "inputs",
    )
    with (root / "summary.json").open("x") as f:
        json.dump(
            {"binary": digest(binary), "cases": rows}, f, sort_keys=True, indent=2
        )
    print("トークン    上書き    権限差のある復元     保存直後       送信終了直後")
    for row in rows:

        def labels(phase, row=row):
            return " ".join("{" + ",".join(x) + "}" for x in row[phase])

        print(
            row["token"].ljust(11),
            row["overwrite"].ljust(9),
            ("到達" if row["write_gain"] else "不達"),
            " " * 12,
            labels("saved").ljust(13),
            labels("sent"),
        )


if __name__ == "__main__":
    main()
