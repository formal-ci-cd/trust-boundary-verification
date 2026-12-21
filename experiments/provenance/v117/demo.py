"""Run the prepared six-case demonstration without executing a workflow or its shell."""

from pathlib import Path
from tempfile import TemporaryDirectory
import sys, argparse
from corpus import modify, V, require, digest

sys.path.insert(0, str(V / "v113"))
from joint import fixture, build
from cli113 import one
from stages import verify, read, extract


def examples():
    for label, material, origin, save, receive, permission, expected in [
        ("同一repo PR", "artifact", "internal", True, True, "write", "0000"),
        ("保存なし", "artifact", "fork", False, True, "write", "1000"),
        ("Cache→main", "cache", "fork", True, True, "write", "1100"),
        ("取得無効", "artifact", "fork", True, False, "write", "1100"),
        ("読取り権限", "artifact", "fork", True, True, "read", "1110"),
        ("書込み権限", "artifact", "fork", True, True, "write", "1111"),
    ]:
        files = fixture(
            dict(
                medium=material,
                origin=origin,
                save=save,
                receive=receive,
                permission=permission,
                create=True,
                enabled=True,
                after="delete",
                label="amber",
            )
        )
        args = [
            "--trace-pr-placement",
            "stages",
            "--trace-lineage",
            "object_0:sample.txt",
            "--lineage-receipt",
            "1:0",
        ]
        if material == "artifact":
            args += ["--assume-upload-input"]
        yield label, modify(files, "present"), args, expected


def demo(b, d):
    print("合成入力    外部PR  PR由来の対象保存  復元  復元先contents書込みあり")
    for i, (label, files, args, expected) in enumerate(examples()):
        dest = d / str(i)
        meta = build(b, dest, files, False, args)
        require(
            isinstance(meta, dict) and meta["primary_property"] == "no_pr_placement",
            "model",
        )
        record = dict(
            model=digest(dest / "pair.smv"), mapping=digest(dest / "pair.smv.map.json")
        )
        answer = one(b, dest, dest / "staged", record, 60, False)
        ctl = verify(b, dest / "pair.smv", dest / "ctl", "ctl", 60, False)
        full = (
            extract(read(dest / "ctl/answer.json"))
            if ctl["answer"] != "unknown"
            else ["unknown"] * 4
        )
        print(
            label,
            *[
                {"reach": "○", "unreachable": "×", "unknown": "?"}[x]
                for x in answer["answer"]
            ],
            sep="    ",
            flush=True,
        )
        require(
            answer["answer"]
            == full
            == ["reach" if bit == "1" else "unreachable" for bit in expected],
            "expected stages",
        )
    print("○ 到達可能，× モデル内で不達，? 未判定．書込み操作・利用は問わない．")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.out:
        args.out.mkdir()
        demo(args.binary.resolve(), args.out)
    else:
        with TemporaryDirectory() as d:
            demo(args.binary.resolve(), Path(d))
