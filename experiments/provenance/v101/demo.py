"""Print four observations in order. Transform only the fixed teaching examples."""

from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
from stages import build, verify, read, extract, require
from joint import fixture


def demo(b, d):
    print(
        "合成入力    外部PR  PR由来の保存  PR由来の復元  その復元先にcontents書込みあり"
    )
    for i, (desc, medium, origin, save, receive, permission, expected) in enumerate(
        [
            ("同一repo PR", "artifact", "internal", True, True, "write", "0000"),
            ("保存なし", "artifact", "fork", False, True, "write", "1000"),
            ("Cache→main", "cache", "fork", True, True, "write", "1100"),
            ("取得無効", "artifact", "fork", True, False, "write", "1100"),
            ("読取り権限", "artifact", "fork", True, True, "read", "1110"),
            ("書込み権限", "artifact", "fork", True, True, "write", "1111"),
        ]
    ):
        f = fixture(
            dict(
                medium=medium,
                origin=origin,
                create=True,
                save=save,
                enabled=True,
                receive=receive,
                permission=permission,
                after="delete",
                label="amber",
            )
        )
        dest = d / str(i)
        meta = build(b, dest, f, False, ["--trace-pr-placement", "stages"])
        require(
            isinstance(meta, dict) and meta["primary_property"] == "no_pr_placement",
            "compiler",
        )
        row = verify(b, dest / "pair.smv", dest / "ctl", "ctl", 60, False)
        cells = (
            extract(read(dest / "ctl/answer.json"))
            if row["answer"] != "unknown"
            else ["unknown"] * 4
        )
        print(
            desc,
            *({"reach": "○", "unreachable": "×", "unknown": "?"}[s] for s in cells),
            sep="    ",
            flush=True,
        )
        require(
            cells == ["reach" if c == "1" else "unreachable" for c in expected],
            "verdict not confirmed",
        )
    print(
        "○ 到達可能，× モデル内で不達，? 未判定．後続での利用・書込み操作は問わない．"
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    if a.out:
        a.out.mkdir()
        demo(a.binary.resolve(), a.out)
    else:
        with TemporaryDirectory() as d:
            demo(a.binary.resolve(), Path(d))
