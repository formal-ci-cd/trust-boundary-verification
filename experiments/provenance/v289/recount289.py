"""Post-hoc product check at the precision shown in NuSMV's -r output."""

from decimal import Decimal
from pathlib import Path

from size289 import PIN, V, design, frozen, read, require, sha


def recount(data, trial):
    panel = design()
    require(
        data.keys() == trial["rows"].keys() == panel.keys()
        and trial["pin"] == sha(frozen(panel)) == PIN,
        "scope",
    )
    for k, row in data.items():
        require(
            "unknown" not in row
            and row["exit"] == 0
            and not row["timeout"]
            and row["args"]
            == ["NuSMV", "-ctt", "-dcx", "-r", "-i", "byjob.ord", "size.smv"],
            k,
        )
    pairs = {}
    for kind in ("K", "R"):
        a = int(data["01-wide-" + kind]["states"])
        b = int(data["04-chain-" + kind]["states"])
        before, rem = divmod(b - a, 9)
        require(rem == 0 and before > 0 and a > before, kind)
        pairs[kind] = before, a - before
    counted = 0
    for k, r in sorted(panel.items()):
        n, chain, kind = r["args"]
        b, h = pairs[kind]
        units = 3 * (n - 1) + 1 if chain else 4 ** (n - 1)
        estimate = b * units + h
        shown = Decimal(data[k]["states"])
        error = Decimal(1).scaleb(shown.as_tuple().exponent) / 2
        require(
            abs(shown - estimate) <= error and data[k]["diameter"] == 12 + 3 * (n - 1),
            k,
        )
        counted += k[:2] != "01" and not (n == 4 and chain)
        if trial["rows"][k]["dynamic"].get("unknown") == "timeout":
            print(k, shown, data[k]["diameter"], round(data[k]["elapsed_ms"] / 1000, 2))
    print("calibration", pairs, "additional settings", counted)
    return pairs


if __name__ == "__main__":
    recount(
        read(Path(__file__).with_name("summary.json").read_bytes()),
        read((V / "v276/results.json").read_bytes()),
    )
