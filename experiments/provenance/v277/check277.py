"""Test packet structure and assessment logic without creating human responses."""

from packet277 import (
    HEAD,
    POLICY,
    compare,
    csv_bytes,
    judge,
    keys,
    packet,
    parse_rules,
    review,
)


def check():
    records = packet()
    require = review.require
    cases = keys()
    require(len(records) == 8, "files")
    for who in ("A", "B"):
        a = records[f"{who}/第1部/問題.md"].decode()
        b = records[f"{who}/第2部/規則.md"].decode()
        for key, (original, case) in review.load()[1].items():
            require(
                a.count("## " + key) == 1 and b.count("## " + key) == 1, "membership"
            )
            body = a.split("## " + key, 1)[1].split("\n## ", 1)[0]
            require(
                case["source_yaml"].strip() in body
                and case["receiver_yaml"].strip() in body,
                "case",
            )
            require(original not in a and original not in b, "alias")
            section = b.split("## " + key, 1)[1].split("\n## ", 1)[0]
            require(section.strip() == POLICY[cases.index(key) % 3], "policy")
        require(not any(t in a for t in POLICY), "premature rule")
    require(records["A/第1部/問題.md"] != records["B/第1部/問題.md"], "order")
    expected = {
        "可": ["許可された復元", "違反", "保留"],
        "不可": ["不達"] * 3,
        "保留": ["保留"] * 3,
    }
    for receipt, values in expected.items():
        require(
            [judge(receipt, r) for r in ("許可", "禁止", "記載なし")] == values,
            "matrix",
        )
    example = {k: ["足りる", "可", "可", "不可"] for k in cases}
    valid = [[k, "禁止", "違反", "検査用", ""] for k in cases]

    def parse(rows):
        return parse_rules(csv_bytes([HEAD, *rows]).decode(), example)

    require(len(parse(valid)) == 20, "well formed")
    for bad in [
        valid[0],
        ["absent", *valid[0][1:]],
        [cases[-1], "許可", "違反", "test", ""],
        [cases[-1], "禁止", "違反", "", ""],
        [cases[-1], "記載なし", "保留", "test", ""],
    ]:
        try:
            parse(valid[:-1] + [bad])
        except ValueError:
            continue
        raise ValueError("invalid ballot")
    x = {k: v + ["禁止", "違反"] for k, v in example.items()}
    y = {**x, cases[0]: ["不足", "可", "保留", "保留", "禁止", "保留"]}
    require(compare(x, y)["規則上の判定"] == {"保留": 1, "一致": 19}, "unknown")
    print(
        "20 pairs, distinct permutations, 9 rule combinations, 5 invalid rows, withheld judgement: OK"
    )


if __name__ == "__main__":
    check()
