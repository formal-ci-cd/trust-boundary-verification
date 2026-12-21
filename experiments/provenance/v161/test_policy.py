"""Make missing evidence, ambiguous locations and opposite policies distinguishable."""

from policy import expressions, need, policy


def site(name):
    return {"original_id": name, "matrix": {}, "run": 1}


def model():
    return {
        "object_receipts": [
            {"job": 0, "step": 0, "received": "x"},
            {"job": 1, "step": 0, "received": "y"},
        ],
        "ir": {"jobs": [site("report"), site("review")]},
        "run_pair": {"object_restorations": {"x": "history0", "y": "history1"}},
    }


def test():
    m = model()
    need(expressions(m)["review"] == "history1", "site")
    m["ir"]["jobs"].reverse()
    need(expressions(m)["review"] == "history0", "order")
    for edit in ("alias", "missing", "duplicate", "matrix", "other_run", "other_step"):
        m = model()
        if edit == "alias":
            m["run_pair"]["object_restorations"]["y"] = "history0"
        if edit == "missing":
            m["object_receipts"].pop()
        if edit == "duplicate":
            m["ir"]["jobs"][1] = site("report")
        if edit == "matrix":
            m["ir"]["jobs"][0]["matrix"] = {"index": 1}
        if edit == "other_run":
            m["ir"]["jobs"][0]["run"] = 0
        if edit == "other_step":
            m["object_receipts"][0]["step"] = 1
        try:
            expressions(m)
        except ValueError:
            continue
        raise ValueError(edit)
    for answers in [None, {}, {"report": True}, {"review": "false"}, {"review": 0}]:
        need(policy(answers, "review") == "unknown", "unknown")
        need(policy(answers, None) == "unspecified", "unspecified")
    a = {"report": True, "review": False}
    need(
        policy(a, "report") == "possible" and policy(a, "review") == "unreachable",
        "policy",
    )
    print("ok")


if __name__ == "__main__":
    test()
