"""Retain local observers only. Keep every transition of the underlying model."""

import hashlib
import json
import re
import subprocess
import sys
import tarfile
from pathlib import Path

from fold import commands, digest, load, logs, reduce_model, require, validate, verify

# isort: split
from cohort import objects


def project(src):
    prefix, hist = src.split("\nVAR\n  v3_seen_", 1)
    base = objects.project(prefix)
    require(
        "object_receipt_" not in base and "v3_seen_" not in base and "v3_received" not in base,
        "feedback",
    )
    pairs = dict(re.findall(r"\((object_receipt_\d+) & !(v3_seen_object_\d+)\)", hist))
    bodies = dict(
        re.findall(
            r"^  next\((object_receipt_\d+)\) := case\n((?:    [^\n]*\n)+)  esac;$",
            prefix,
            re.MULTILINE,
        )
    )
    require(bodies.keys() == pairs.keys() and pairs, "unmatched")
    excluded = set(re.findall(r"^INVAR !(object_\d+)$", hist, re.MULTILINE))
    # Only the observation suffix may be omitted. Retain restrictions verbatim.
    cut = hist.index("  v3_wrong_order := ")
    restrictions = hist[hist.index(";\n", cut) + 2 :]
    require(
        all(x.startswith(("TRANS ", "INVAR !object_")) for x in restrictions.splitlines() if x),
        "suffix",
    )
    keep = {
        r: h
        for r, h in pairs.items()
        if h.removeprefix("v3_seen_") not in excluded and " : TRUE;" in bodies[r]
    }
    require(keep and all(bodies[r].endswith(f"    TRUE : {r};\n") for r in keep), "latch")
    for r in keep:
        require(f"  init({r}) := FALSE;" in prefix and f"  {r} : boolean;" in prefix, "initial")
    selected = list(keep) + [r + "_untrusted" for r in keep] + list(dict.fromkeys(keep.values()))
    appendix = "\nVAR\n" + "".join("  " + k + " : boolean;\n" for k in selected) + "ASSIGN\n"
    for k in selected:
        require(f"  init({k}) := FALSE;" in src, "init")
        start = src.index("  next(" + k + ") := ")
        end = (
            src.index("  esac;\n", start) + 8
            if k.startswith("object_receipt_")
            else src.index(";\n", start) + 2
        )
        appendix += f"  init({k}) := FALSE;\n" + src[start:end]
    appendix += (
        "DEFINE\n  v3_received := "
        + objects.join(list(keep))
        + ";\n  v3_wrong_order := "
        + objects.join([f"({r} & !{h})" for r, h in keep.items()])
        + ";\n"
    )
    out = base + appendix + restrictions
    require(
        out.split("\nVAR\n  object_receipt_")[0] + restrictions == base + restrictions, "base drift"
    )
    return (
        out,
        excluded,
        {
            "before": len(pairs),
            "after": len(keep),
            "machine": hashlib.sha256((base + restrictions).encode()).hexdigest(),
        },
    )


def run(root, mode, d):
    if mode == "control":
        d.mkdir()
        for tag, want in [("normal", "present"), ("skip", "unconfirmed")]:
            wd = d / tag
            wd.mkdir()
            f = root / "fold" / (tag + "folded") / "model.smv"
            text, _, info = project(f.read_text())
            model = wd / "model.smv"
            model.write_text(text)
            p = subprocess.run(
                ["NuSMV", "-int"],
                cwd=wd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                input=commands("object", 26),
                timeout=90,
                check=False,
            )
            (wd / "solver.log").write_bytes(p.stdout)
            status, _ = validate(p.stdout, p.returncode, 26, "object", model)
            require(status == want, "control " + tag)
            print(tag, info)
        return
    report = {}
    for label, i, order in [("small", 328, [0, 1]), ("object", 238, [25, 26])]:
        wd = d / label
        source = root / "fold" / label / f"{i}.smv"
        require(digest(source) == load(root / "fold/audit.json")[label]["result"], "base")
        text, excluded, info = project(source.read_text())
        require(info["after"] == 2, "scope")
        # Rebuild the underlying constrained machine independently from the
        # save-only compilation. It must not rely on any receipt variables.
        save = root / "c5/save" / f"{i}.smv"
        require(
            digest(save) == load(root / "c5/initial.json")["save"][str(i)]["model"], "save identity"
        )
        expected, ignored, _ = reduce_model(save.read_text(), order)
        require(
            excluded == ignored
            and hashlib.sha256(expected.encode()).hexdigest() == info["machine"],
            "changed base",
        )
        target = wd / source.name
        req = commands("object", 26)
        files = [wd / "commands", wd / "order", target]
        pin = wd / "SHA256SUMS"
        if mode == "prepare":
            wd.mkdir()
            target.write_text(text)
            files[0].write_bytes(req)
            files[1].write_text(str(i) + "\n")
            pin.write_text("".join(digest(f) + "  " + f.name + "\n" for f in files))
            with tarfile.open(wd / "input.tar.gz", "x:gz") as t:
                for f in [*files, pin]:
                    t.add(f, arcname=f.name)
            print(label, info, digest(pin))
        else:
            require(
                files[0].read_bytes() == req
                and files[1].read_text() == str(i) + "\n"
                and target.read_text() == text
                and pin.read_text() == "".join(digest(f) + "  " + f.name + "\n" for f in files),
                "input",
            )
            raw = logs(wd / "traces.tgz", [{"id": i}])
            log = raw[f"{i}/solver.log"]
            code, sec, h, name = raw[f"{i}/status"].decode().split()
            require(hashlib.sha256(log).hexdigest() == h and name == "solver.log", "log")
            status, first = validate(log, int(code), 26, "object", target)
            if status == "present":
                verify(log, 26, "object", order, excluded)
                require(
                    re.search(rb"^ +transfer = TRUE *$", log, re.MULTILINE), "no actual transfer"
                )
            print(label, status, first, code, sec)
            report[label] = dict(
                **info,
                status=status,
                first=first,
                exit=int(code),
                base=digest(source),
                sha=digest(target),
                seconds=int(sec),
            )
            if label == "small":
                require(status == "present", "lost control")
                if mode == "calibrate":
                    return
    if mode == "finish":
        (d / "answers.json").write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    run(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]))
