"""Print only checked properties. Leaves the generated sources, results, and traces for inspection."""

import json
import subprocess
import sys
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v418"))
from design418 import source

EXAMPLES = ["free-ww-w-0-u", "always-rw-r-0-0", "after-rw-r-0-0"]
LABELS = [
    "saved_entry_gain",
    "saved_entry_plain",
    "saved_same_initial",
    "saved_entry_both_received",
    "sent_entry_both_received",
]


def invoke(work, tool, tag, args):
    with (work / (tag + ".out")).open("xb") as output:
        subprocess.run(
            [str(tool), *args], cwd=work, stdout=output, check=True, timeout=200
        )


def demo(work, tool):
    work.mkdir()
    print("入力  権限差あり  差なし  同じ初期点  同じ保存直後  同じ送信終了直後")
    for k in EXAMPLES:
        d = work / k
        d.mkdir()
        for name, blob in source(*k.split("-")).items():
            (d / name).write_bytes(blob)
        invoke(
            d,
            tool,
            "compile",
            [
                "compile",
                "source.yml",
                "reader.yml",
                "--scenario",
                "settings.json",
                "--compare-initial-outcomes",
                "--output",
                "pair.smv",
            ],
        )
        m = json.loads((d / "pair.smv.map.json").read_bytes())
        [obj] = [o for o in m["objects"] if o["name"] == "report" and not o["cache"]]
        names = ["no_delivery_" + obj["id"] + "_" + suffix for suffix in LABELS]
        props = {n: m["properties"][n] for n in names}
        invoke(
            d,
            tool,
            "result",
            [
                "verify",
                "pair.smv",
                "--job-order",
                "--monolithic",
                "--log",
                "verify.log",
                "--timeout",
                "180",
                *[t for n in names for t in ("--property", n)],
            ],
        )
        r = json.loads((d / "result.out").read_bytes())
        if not (
            r["initial_states_nonempty"] is True
            and r["ctl_initial_states_nonempty"] is True
            and r["status"] == "completed-with-unknown-coverage"
            and [v["code"] for v in m["ir"]["diagnostics"]]
            == ["cache-inventory-closed"]
            and r["selected_properties"] == props
        ):
            raise ValueError((k, r["status"]))
        values = {v["expression"]: v["value"] for v in r["properties"]}
        if (
            len(values) != len(r["properties"])
            or set(values) != set(props.values())
            or not all(type(v) is bool for v in values.values())
        ):
            raise ValueError(k)
        flags = [not values[props[n]] for n in names]
        print(k, *("可" if x else "不可" for x in flags), flush=True)
    print("有限モデル内の判定．全例で初期Cacheを空に固定した診断あり．")


if __name__ == "__main__":
    demo(Path(sys.argv[2]).resolve(), Path(sys.argv[1]).resolve())
