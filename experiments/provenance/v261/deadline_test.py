"""Exercise a deadline before NuSMV starts, using a fresh output root."""

import sys
import time
from pathlib import Path

from audit261 import audit
from solve261 import case, design, main, read, require


def exercise(d, b):
    # Force the wall-clock allowance to be exhausted after translation.
    main(d, b, 0, False, False, False)
    main(d, b, 0, False, True, False)
    r = audit(d, b, d / "verified.json")
    require(len(r["rows"]) == 110 and not list(d.glob("*/answer.log")), "no solver")
    for v in r["rows"].values():
        require(v["unknown"] == "not-started" and "answers" not in v, "negative")
    # A real call must still work after an earlier group expired.
    item = design()["02-02-split"]
    answered = case(d / "control", b, item, int(time.time() + 180), False)
    require(
        answered == case(d / "control", b, item, 0, True)
        and answered["answers"] == item["expected"],
        "control",
    )
    # Isolated contradictory record, leaving all actual measurements intact.
    bad = d / "negative"
    case(bad, b, item, 0, False)
    with (bad / "answer.log").open("x") as stream:
        stream.write("unexpected")
    try:
        case(bad, b, item, 0, True)
    except ValueError as err:
        require("unexpected answer" in str(err), "diagnostic")
    else:
        raise ValueError("contradictory record")
    print(
        len(read((d / "verified.json").read_bytes())["rows"]),
        "expired; live control and inconsistent log checked",
    )


if __name__ == "__main__":
    exercise(Path(sys.argv[1]), Path(sys.argv[2]).resolve())
