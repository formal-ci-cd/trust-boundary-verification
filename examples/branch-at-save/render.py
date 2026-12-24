"""Assemble a self-contained classroom demonstration from the 64 recorded CTL runs."""

import json
import sys
from itertools import product
from pathlib import Path

HERE = Path(__file__).resolve().parent
V = HERE.parents[1] / "experiments/provenance"
sys.path.insert(0, str(V / "v340"))
from trial340 import check, digest, inputs, read, registry, require


def build():
    data = read((V / "v340/results.json").read_bytes())
    observations = read((V / "v342/results.json").read_bytes())
    certificate = read((V / "v343/results.json").read_bytes())
    for group in ("v340", "v342"):
        require(
            digest((V / group / "results.json").read_bytes())
            == certificate["sha256"][group],
            group,
        )
    check(data, registry())
    rows = {}
    for k, r in data["rows"].items():
        bits = tuple(map(int, k))
        table = []
        # e and l are the EARLIER-finishing upload within each stage.
        for e, l in product((0, 1), repeat=2):
            early_fail = not bits[1 - e]
            late_fail = not bits[3 - l]
            failed = early_fail or late_fail
            table.append([failed, bool(bits[4 + int(failed)])])
        by_entry = [{table[2 * j + y][1] for y in range(2)} for j in range(2)]
        names = ["only_yes", "only_no", "branch", "stuck"]
        flags = {
            s: any(a == b for a in by_entry)
            for s, b in zip(names, [{True}, {False}, {True, False}, set()], strict=True)
        }
        result = r["observation"]["answers"]
        entry = {n: result["no_boundary_outcome_saved_entry_" + n] for n in flags}
        require(flags == entry, k)
        require(
            result["to_failure"] == any(f for f, b in table)
            and result["to_success"] == any(not f for f, b in table)
            and result["no_pr_artifact_boundary"] == any(b for f, b in table)
            and not result["no_boundary_outcome_sent_branch"],
            "receiver",
        )
        require(
            result["no_pr_object_restored"]
            and not result["joint"]
            and not result["terminal_without_receipt"],
            "receipt",
        )
        mixed = bool(
            result["no_boundary_outcome_saved_yes"]
            and result["no_boundary_outcome_saved_no"]
        )
        require((k in observations["rows"]) == mixed, "observation population")
        rows[k] = {
            "table": table,
            "answers": entry,
            "model": r["model"],
            "log": r["observation"]["log"],
            "same": mixed,
        }
    sample = inputs(tuple(map(int, "011101")))
    source = sample["source.yml"].decode().splitlines()
    reader = sample["reader.yml"].decode().splitlines()
    ids = [i for i, line in enumerate(reader) if "permissions:" in line]
    require(len(ids) == 2, "reader source")
    # Reconstruct each displayed line from compact varying fields, then byte-check it.
    for k in rows:
        text = source.copy()
        dest = reader.copy()
        for i, d in enumerate((11, 21, 43, 54)):
            text[d - 1] = (
                text[d - 1].rsplit(" ", 1)[0]
                + " "
                + ("true" if k[i] == "1" else "false")
            )
        for idx, d in enumerate(ids):
            dest[d] = (
                dest[d].rsplit(" ", 1)[0]
                + " "
                + ("write" if k[4 + idx] == "1" else "read")
                + "}"
            )
        expected = inputs(tuple(map(int, k)))
        require(
            expected["source.yml"] == ("\n".join(text) + "\n").encode()
            and expected["reader.yml"] == ("\n".join(dest) + "\n").encode(),
            "displayed files",
        )
    return {
        "rows": rows,
        "source": source,
        "reader": reader,
        "ids": ids,
        "settings": json.loads(sample["settings.json"]),
    }


def main():
    data = build()
    template = (HERE / "view.html").read_text()
    require(template.count("__RECORDS__") == 1, "template")
    rendered = template.replace(
        "__RECORDS__", json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    )
    with Path(sys.argv[1]).open("x") as f:
        f.write(rendered)


if __name__ == "__main__":
    main()
