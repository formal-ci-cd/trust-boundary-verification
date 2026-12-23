"""Check the precision of the printed counts and separate unanswered cases."""

from pathlib import Path

from product import compare, design, read, require


def recount():
    data = read(Path(__file__).with_name("results.json").read_bytes())["rows"]
    ref = design()
    require(data.keys() == ref.keys(), "inventory")
    answered = 0
    unresolved = []
    for k, r in data.items():
        exp = ref[k]["predicted"]
        require(r["expected"] == exp and r["limit"] == 1800, "plan")
        if r["display"] is None:
            require(r["timeout"] and r["exit"] != 0 and "matched" not in r, k)
            unresolved.append(k)
            continue
        require(
            r["exit"] == 0
            and not r["timeout"]
            and r["matched"]
            and compare(r["display"], exp),
            k,
        )
        answered += 1
    for phase in ["early", "late"]:
        base = int(data["03-waiting-" + phase]["display"])
        require(
            int(data["03-wide-" + phase]["display"]) - base == 1620, "post-activation"
        )
    return {"matched": answered, "timeouts": unresolved}


if __name__ == "__main__":
    print(recount())
