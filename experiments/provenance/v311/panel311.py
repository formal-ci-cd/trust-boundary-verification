"""Only inert, predeclared workflow pairs, with no invocation of a workflow."""

import sys
from hashlib import sha256
from pathlib import Path

P = Path(__file__).resolve().parent
V = P.parent
sys.path.insert(0, str(V / "v306"))
from controls306 import data, encode, registry

NAMES = ("source.yml", "reader.yml")
PIN306 = "a72ac4f86804e59404989dc741750dfc40b26fa849f10794a6c3ab3d86694574"


def digest(raw):
    return sha256(raw).hexdigest()


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


def workflows():
    need(digest(encode(registry())) == PIN306, "source")
    for k, files, answer in data():
        yield k, files, answer
        if k[3:] in ("job-base", "job-identity", "job-different"):
            for kind, line in [
                ("read", b"cat inbox/note.txt"),
                ("constant", b"echo note"),
            ]:
                extra = files["reader.yml"] + b"      - run: " + line + b"\n"
                yield k + "-" + kind, {**files, "reader.yml": extra}, answer


def panel():
    rows = {}
    for k, f, e in workflows():
        sid = digest(b"\0".join(f[n] for n in NAMES))[:16]
        rows[k] = {
            "scanner": sid,
            "hashes": {n: digest(f[n]) for n in NAMES},
            "settings": digest(f["settings.json"]),
            "expected": e,
        }
    need(
        len(rows) == 84 and len({v["scanner"] for v in rows.values()}) == 42, "registry"
    )
    for k, r in rows.items():
        if k.startswith("0"):
            twin = rows["1" + k[1:]]
            need(
                r["scanner"] == twin["scanner"]
                and r["hashes"] == twin["hashes"]
                and r["settings"] != twin["settings"],
                k,
            )
    return rows


def prepare(root, audit=False):
    rows = panel()
    need(encode(rows) == (P / "registry.json").read_bytes(), "precommit")
    if not audit:
        root.mkdir()
        (root / "codeql").mkdir()
        (root / "zizmor").mkdir()
    for key, files, _ in workflows():
        sid = rows[key]["scanner"]
        d = root / "inputs" / "0" / sid / ".github/workflows"
        if not audit and key.startswith("0"):
            d.mkdir(parents=True)
            for n in NAMES:
                (d / n).write_bytes(files[n])
        need(
            set(p.name for p in d.iterdir()) == set(NAMES)
            and all((d / n).read_bytes() == files[n] for n in NAMES),
            key,
        )
    need(
        {p.name for p in (root / "inputs" / "0").iterdir()}
        == {r["scanner"] for r in rows.values()},
        "scanner files",
    )
    return rows


if __name__ == "__main__":
    if len(sys.argv) == 1:
        print(digest(encode(panel())), len(panel()))
    else:
        prepare(Path(sys.argv[1]), "--audit" in sys.argv)
