"""Require disagreement, missing trials and false answers to fail the paired audit."""

from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
from unittest.mock import patch

from queue267 import P, main, read, status


def exercise():
    path = P / "results.json"
    blob = path.read_bytes()
    original = read(blob)
    groups = {status(r): k for k, r in original["rows"].items()}
    with redirect_stdout(StringIO()):
        main(path)

    def check(data, label):
        def altered(b):
            return data if b == blob else read(b)

        with patch("queue267.read", altered), redirect_stdout(StringIO()):
            try:
                main(path)
            except ValueError:
                return
        raise ValueError("accepted invalid record: " + label)

    tests = (
        "drop",
        "model",
        "probe",
        "flip",
        "not-started",
        "timeout",
        "duration",
        "binary",
    )
    for name in tests:
        data = deepcopy(original)
        rows = data["rows"]
        key = groups["complete"]
        if name == "drop":
            del rows[key]
        elif name in ("model", "probe"):
            rows[key][name] = "0" * 64
        elif name == "flip":
            answers = rows[key]["answers"]
            answers["restore"] = not answers["restore"]
        elif name in ("not-started", "timeout"):
            rows[groups[name]]["answers"] = rows[key]["answers"]
        elif name == "duration":
            rows[groups["not-started"]]["ms"] = 0
        elif name == "binary":
            data["meta"]["binary"] = "0" * 64
        check(data, name)
    print("original accepted; altered records rejected:", len(tests))


if __name__ == "__main__":
    exercise()
