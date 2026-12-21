"""Portable inert synthetic examples. Freeze first, without invoking Rust or NuSMV."""

import sys
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v156"))
from fixtures156 import digest, dump, inputs, need


def cases():
    b = (False, True)
    return product(
        b, ("new", "skip", "missing"), b, b, ("either", "success", "failure"), b
    )


def reference(first, second, replace, keep, receive, write):
    delivered = set()
    any_save = False
    archive_bytes = {"old": b"original\n", "new": b"revision\n"}
    for delete in [False, True] if replace else [False]:
        with TemporaryDirectory() as root:
            parcel = Path(root) / "parcel.zip"

            def put(label, path=parcel):
                with ZipFile(path, "x") as writer:
                    writer.writestr(label + ".txt", archive_bytes[label])

            if first:
                put("old")
            failed = False
            if second == "new":
                if parcel.exists() and delete:
                    parcel.unlink()
                if parcel.exists():
                    failed = not keep
                else:
                    put("new")
            any_save |= parcel.exists()
            passed = "failure" if failed else "success"
            if receive not in (passed, "either") or not parcel.exists():
                continue
            with ZipFile(parcel) as reader:
                [name] = reader.namelist()
                key = name.split(".")[0]
                need(reader.read(name) == archive_bytes[key], "bytes")
                delivered.add(key)
    return {
        "start": True,
        "save": any_save,
        "p2": bool(delivered),
        "write": write and bool(delivered),
        "old": "old" in delivered,
        "new": "new" in delivered,
        "both": False,
        "wrong_old": False,
        "wrong_new": False,
    }


def docs(first, second, replace, keep, receive, write):
    old = str(first).lower()
    name = "absent.txt" if second == "missing" else "new.txt"
    src = f"""    steps:
      - run: echo original > old.txt
      - if: {old}
        uses: actions/upload-artifact@v4
        with:
          name: parcel
          path: old.txt
      - run: echo revision > new.txt
      - if: {str(second != "skip").lower()}
        continue-on-error: {str(keep).lower()}
        uses: actions/upload-artifact@v4
        with:
          name: parcel
          path: {name}
          if-no-files-found: warn
          overwrite: {str(replace).lower()}
"""
    test = (
        "true"
        if receive == "either"
        else f"github.event.workflow_run.conclusion == '{receive}'"
    )
    dst = f"""    if: {test}
    permissions: {{actions: read, contents: {"write" if write else "read"}}}
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: parcel
          path: inbox
          github-token: ${{{{ github.token }}}}
          run-id: ${{{{ github.event.workflow_run.id }}}}
"""
    return inputs("pull_request", True, src, dst)


def index():
    return {
        f"e{i:03d}": {
            "params": list(c),
            "files": {k: digest(v) for k, v in docs(*c).items()},
            "expected": reference(*c),
        }
        for i, c in enumerate(cases())
    }


if __name__ == "__main__":
    p = Path(sys.argv[1])
    data = index()
    need(
        len(data) == len({tuple(v["files"].values()) for v in data.values()}) == 144,
        "size",
    )
    dump(p, data)
    print(digest(p.read_bytes()), sum(v["expected"]["p2"] for v in data.values()))
