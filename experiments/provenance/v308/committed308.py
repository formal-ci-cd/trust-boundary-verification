"""Check the committed integration packet without reading local trial outputs or editing the worktree."""

import argparse
import subprocess
import sys
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[3]
FILES = [
    ":(glob)experiments/provenance/v*/*.py",
    *[
        f":(glob)experiments/provenance/v[345]??/*.{ext}"
        for ext in ("json", "jsonl", "rb", "json.gz", "xz", "sha256", "md")
    ],
    "experiments/provenance/v492/fixed.xml.gz",
    "experiments/provenance/v524/paired.tsv",
    *[f":(glob)experiments/provenance/v{i}/workflows/*.yml" for i in (531, 535, 537)],
    "experiments/provenance/v537/action.yml",
    "experiments/provenance/sample.py",
    "experiments/provenance/v531/pairs.tsv",
    "experiments/provenance/v539/comparison.tsv",
    "experiments/provenance/v539/matched.tsv",
    "experiments/provenance/v540/timing.tsv",
    "experiments/provenance/v550/selection.yml",
    "experiments/provenance/v556/generation.yml",
    "experiments/provenance/v559/hidden.yml",
    "experiments/provenance/v561/source.yml",
    "experiments/provenance/v561/reader.yml",
    "experiments/provenance/v532/ballot.csv",
    "experiments/public-cases/registry/evaluation/comparison-induction.csv",
    "experiments/provenance/v297/expected.tsv",
    "experiments/provenance/v299/summary.json",
    "experiments/provenance/v185/results.json",
    "experiments/provenance/v284/summary.json",
    "experiments/provenance/v289/summary.json",
    "experiments/provenance/v332/*-single.log",
    "assets/action-references.json",
    "assets/artifact-variants.json",
    "assets/artifact-variants-reviewed.json",
    "assets/artifact-variants-extended.json",
    "assets/artifact-variants-initial.json",
    "experiments/provenance/v564/comparison.tsv",
    "experiments/provenance/v566/comparison.tsv",
    ":(glob)experiments/provenance/v572/*.lean",
    ":(glob)experiments/provenance/v576/*.lean",
    "examples/validated-transfer",
    "assets/official-compatibility.json",
    "experiments/public-cases/registry/cases.json",
    "tools/visualizer/model.py",
    "examples/receipt-dependencies",
    "examples/receipt-contention",
    "examples/receipt-receiver",
    "examples/receipt-on-failure",
    "examples/branch-at-save",
    "examples/receipt-evidence",
]


def main():
    flags = argparse.ArgumentParser(description=__doc__)
    flags.add_argument(
        "--extended",
        action="store_true",
        help="recompute the additional graph reference comparisons",
    )
    args = flags.parse_args()
    commit = subprocess.check_output(
        ["git", "rev-parse", "--verify", "HEAD^{commit}"], cwd=ROOT, text=True
    ).strip()
    print("Verifying committed inputs at", commit, flush=True)
    with TemporaryDirectory(prefix="workflow-smv-review-") as tmp:
        folder = Path(tmp) / "inputs"
        folder.mkdir()
        archive = Path(tmp) / "inputs.tar"
        with archive.open("xb") as dst:
            subprocess.run(
                ["git", "archive", "--format=tar", commit, "--", *FILES],
                cwd=ROOT,
                stdout=dst,
                check=True,
            )
        with tarfile.open(archive, "r:") as src:
            for entry in src:
                if not (entry.isfile() or entry.isdir()):
                    raise ValueError(entry.name)
                src.extract(entry, path=folder, filter="data")
        cmd = [sys.executable, "-B", "experiments/provenance/v308/verify308.py"]
        if args.extended:
            cmd.append("--extended")
        subprocess.run(cmd, cwd=folder, check=True)
    print("Committed checks passed at", commit)


if __name__ == "__main__":
    main()
