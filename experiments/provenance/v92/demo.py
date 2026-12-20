"""Six fixed examples. Only workflow-smv and NuSMV run, never the input steps."""

from pathlib import Path
from tempfile import TemporaryDirectory
import argparse, sys

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v79"))
from experiment import fixture, build, require
from cli import verify
from joint import SYMBOLS, safety


def show(b, root):
    print("起点 媒体 受信側contents 取得 一般の配置 外部PR由来 書込みあり")
    for i, (origin, medium, permission, receive, expected) in enumerate(
        [
            ("fork", "artifact", "write", True, "111"),
            ("fork", "artifact", "read", True, "110"),
            ("internal", "artifact", "write", True, "100"),
            ("fork", "artifact", "write", False, "000"),
            ("fork", "cache", "write", True, "000"),
            ("main", "cache", "write", True, "100"),
        ]
    ):
        f = fixture(
            dict(
                medium=medium,
                origin=origin,
                permission=permission,
                receive=receive,
                enabled=True,
                create=True,
                save=True,
                after="delete",
                label="amber",
            )
        )
        results = []
        for mode, sym in SYMBOLS.items():
            d = root / str(i) / mode
            meta = build(b, d, f, False, ["--trace-pr-placement", mode])
            require(
                isinstance(meta, dict) and meta["primary_property"] == "no_" + sym,
                "model",
            )
            model = d / "pair.smv"
            if not results:
                results.append(verify(b, model, d / "ctl", "ctl", 60, False)["answer"])
            results.append(safety(b, model, d / "bdd", "bdd", sym, 60, False)["answer"])
        print(
            origin,
            medium,
            permission,
            "有効" if receive else "無効",
            *(
                {"reach": "到達", "unreachable": "不達", "unknown": "未決"}[v]
                for v in results
            ),
            flush=True,
        )
        require(
            results == ["reach" if x == "1" else "unreachable" for x in expected],
            "demo not confirmed",
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    if a.out:
        a.out.mkdir()
        show(a.binary.resolve(), a.out)
    else:
        with TemporaryDirectory() as t:
            show(a.binary.resolve(), Path(t))
