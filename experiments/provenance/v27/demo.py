"""Render the four local synthetic witness pairs. No external assets or server."""

import argparse
import json
from pathlib import Path

import guards
from intervene import check, digest, execute, full, identify, read, require, variables


def extract(root, group, flow):
    d = root / group / flow
    orig = identify(d / "model", d / "first", flow)
    execute(argparse.Namespace(dest=d, flow=flow, audit=True), orig)
    src, old, p = orig
    code = (src / "model.smv").read_text()
    log = d / flow / "result.log"
    new = list(
        full(
            check.parse(log.read_text(), p["depth"], False), variables(code), p["depth"]
        )
    )
    guards.compare(code, old, new, p)
    m = read(src / "model.smv.map.json")
    [receipt] = m["object_receipts"]
    require(receipt["step"] == 0, "restore")
    target = p["path"]
    actions = ["job 開始", "Cache を復元", "make"]
    if group == "replace":
        actions += ["rm answer.txt", "make again"]
    actions += ["cat answer.txt"]
    require(len(actions) == p["depth"], "shape")
    rows = []
    for i, label in enumerate(actions, 1):
        pair = []
        for seq in (old, new):
            s, x, t = [z[2] for z in seq[2 * i - 2 : 2 * i + 1]]
            require(
                t[receipt["received"]] == ("TRUE" if i >= 2 else "FALSE"),
                "receipt history",
            )
            if i >= 2:
                require(
                    s["pc_j0"] == f"s{i - 2}"
                    and t[f"outcome_j0_s{i - 2}"] == "v73756363657373",
                    "step outcome",
                )
            pair.append(
                {
                    "exists": t[target] == "TRUE",
                    "shared": t[p["shared"]] == "TRUE",
                    "observed": t[p["observed"]] == "TRUE",
                    "read": x["may_read_j0"] == "TRUE",
                    "depends": x.get("depends_" + target) == "TRUE",
                    "pc": t["pc_j0"],
                }
            )
        rows.append({"i": i, "step": label, "a": pair[0], "b": pair[1]})
    return {
        "rows": rows,
        "flip": p["write_at"],
        "model": digest(src / "model.smv"),
        "before": digest(d / "first/trace.xml"),
        "after": digest(log),
        "yaml": (d / "input.yml").read_text(),
    }


def main(a):
    data = {
        f"{g}-{f}": extract(a.samples, g, f)
        for g in ("direct", "replace")
        for f in ("all", "per-output")
    }
    template = Path(__file__).with_name("demo.html.in").read_text()
    payload = json.dumps(data, ensure_ascii=False).replace("<", r"\u003c")
    with a.html.open("x") as fp:
        fp.write(template.replace("/*CASES*/", payload))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("samples", type=Path)
    p.add_argument("html", type=Path)
    main(p.parse_args())
