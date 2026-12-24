"""Negative controls for the saved evidence and two illustrative one-line changes."""

from copy import deepcopy

from compare356 import checked, differences, load, summarize
from design356 import design, digest, encode, need, workflows


def check_changes():
    # One row is a multiset item: a rule and all its locations.
    a = ["rule", [["source.yml", 3, 3]]]
    moved = ["rule", [["source.yml", 4, 4]]]
    another = ["alternative", a[1]]
    need(differences([a], [a]) == [0, 0, 0], "equal")
    need(differences([a], [moved]) == [0, 0, 1], "line")
    need(differences([a], [another]) == [0, 1, 1], "rule")
    need(differences([a], [a, a]) == [1, 1, 1], "duplicates")


def fail_closed(data):
    for defect in (
        "no_pair",
        "other_build",
        "missing_rule",
        "missing_tool",
        "no_binding",
    ):
        edited = deepcopy(data)
        if defect == "no_pair":
            edited["records"].pop("010101")
        if defect == "other_build":
            edited["zizmor"] = "0" * 64
        if defect == "missing_rule":
            edited["rules"]["default"].pop()
        if defect == "missing_tool":
            next(iter(edited["classes"].values())).pop("broad")
        if defect == "no_binding":
            edited["records"]["010101"] = "unbound"
        try:
            checked(edited)
        except ValueError:
            continue
        raise ValueError(defect)


def move_one(data):
    # Check that an isolated location shift affects just the adjacent pairs
    # for a one-bit difference, including v343's selected subset.
    x = deepcopy(data)
    tags = x["records"]
    current = tags["010101"]
    signature = deepcopy(x["classes"][current])
    _, loc = signature["zizmor"][0]
    loc[0][1] += 1
    loc[0][2] += 1
    signature["zizmor"].sort()
    new = digest(encode(signature))[:16]
    need(new not in x["classes"], "new class")
    x["classes"][new] = signature
    tags["010101"] = new
    if current not in tags.values():
        del x["classes"][current]
    report = summarize(x)["groups"]
    for group, n in {
        "one_line": 6,
        "sender": 4,
        "rights": 2,
        "v343": 2,
        "all": 63,
    }.items():
        need(report[group]["changes"]["zizmor"] == [0, 0, n], group)


def illustrative():
    rows, _ = design()
    left = "011101"
    for k, f, n in (("111101", "source.yml", 11), ("011100", "reader.yml", 21)):
        a, b = workflows(left), workflows(k)
        changed = [
            (name, i)
            for name in a
            for i, (x, y) in enumerate(
                zip(a[name].splitlines(), b[name].splitlines(), strict=True), 1
            )
            if x != y
        ]
        need(changed == [(f, n)], k)
        need(
            rows[left]["main"] == 1
            and rows[k]["main"] == 0
            and rows[k]["success"] == 1
            and rows[k]["failure"] == int(k == "011100"),
            k,
        )


if __name__ == "__main__":
    original = load("scanners.json")
    check_changes()
    fail_closed(original)
    move_one(original)
    illustrative()
    print(
        "5 invalid records refused, multiset controls, shifted-location counts and 2 examples verified"
    )
