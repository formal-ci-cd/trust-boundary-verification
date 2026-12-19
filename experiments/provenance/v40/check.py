"""Lightweight internal checks on the published aggregate tables, without private inputs."""

import json
from collections import Counter
from pathlib import Path

SRC = Path(__file__).resolve().parent


def check(ok, name):
    if not ok:
        raise ValueError(name)


def read(name):
    return json.loads((SRC / name).read_text())


def verify():
    report = read("summary.json")
    total = report["total"]
    audit = read("audit.json")
    controls = read("controls.json")
    for k in ["dev", "confirm", "total"]:
        r = report[k]
        direct = {a: g for a, g in r["actions"].items() if not a.startswith("setup-")}
        check(len(direct) in [5, 6], "actions")
        check(sum(r["groups"].values()) == r["inputs"], "files")
        check(
            r["inputs"] - r["groups"]["absent"] == r["all"]["files"], "explicit files"
        )
        check(
            r["compiled"] + sum(x["inputs"] for x in r["rejections"].values())
            == r["inputs"],
            "rejections",
        )
        check(
            sum(s["core_inputs"] for s in r["rejections"].values())
            == r["groups"]["rejected"],
            "rejected explicit",
        )
        grades = Counter()
        for site in direct.values():
            check(site["steps"] == sum(site["grades"].values()), "action total")
            grades.update(site["grades"])
        check(
            grades == r["all"]["grades"] and sum(grades.values()) == r["all"]["steps"],
            "site denominator",
        )
        check(
            grades["none"] + grades["partial"]
            == sum(r["failure_reasons"].values())
            == r["gap"]["steps"],
            "gap",
        )
        check(
            r["groups"]["mixed"] + r["groups"]["missing"] == r["gap"]["files"], "mixed"
        )
        check(
            sum(r["dependencies"].values())
            == r["failure_reasons"]["workspace-path"]
            == r["path_volume"]["steps"],
            "paths",
        )
        check(sum(r["cross"].values()) == r["inputs"], "scope")
        check(sum(r["setup_roles"].values()) == r["setup"]["steps"], "setup")
        for key, roles in r["roles"].items():
            check(
                Counter(roles["direct"]) + Counter(roles["alias"]) == roles["total"],
                key,
            )
    for field in ["groups", "cross", "failure_reasons", "dependencies", "setup_roles"]:
        check(
            Counter(report["dev"][field]) + Counter(report["confirm"][field])
            == total[field],
            field,
        )
    check(total["all"]["grades"] == audit["operation_check"], "second count")
    check(len(controls["cases"]) == 40, "controls")
    for name, r in controls["cases"].items():
        if name.endswith(("-output", "-runtime-env")):
            check(
                r["role"] == "none"
                and r["paths"] == []
                and r["diagnostics"] == ["workspace-path"],
                name,
            )
        else:
            check(r["role"] == "all" and r["paths"] == ["/workspace/store"], name)
    print(
        "inputs",
        total["inputs"],
        "direct",
        total["all"]["files"],
        "groups",
        total["groups"],
    )
    print(
        "steps",
        total["all"]["steps"],
        audit["operation_check"],
        "controls",
        len(controls["cases"]),
    )


if __name__ == "__main__":
    verify()
