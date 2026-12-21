"""Create only fixed, inert fixtures and freeze the policy before any checks."""

import itertools
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v156"))
from fixtures156 import bits, digest, dump, inputs, need


def cases():
    for flags in itertools.product([False, True], repeat=7):
        save, failed, strict, report, review, rw, vw = flags
        source = f"""    steps:
      - run: echo card > note.txt
      - if: {str(save).lower()}
        uses: actions/upload-artifact@v4
        with:
          name: receipt
          path: note.txt
      - if: {str(failed).lower()}
        run: exit 1
"""

        def job(name, fetch, write, strict=strict):
            guard = (
                "github.event.workflow_run.conclusion == 'success'"
                if name == "review" and strict
                else "true"
            )
            return f"""  {name}:
    runs-on: ubuntu-latest
    if: {guard}
    permissions: {{actions: read, contents: {"write" if write else "read"}}}
    steps:
      - if: {str(fetch).lower()}
        uses: actions/download-artifact@v4
        with:
          name: receipt
          path: incoming
          github-token: ${{{{ github.token }}}}
          run-id: ${{{{ github.event.workflow_run.id }}}}
"""

        first = job("report", report, rw)
        second = job("review", review, vw)
        a = save and report
        b = save and review and not (strict and failed)
        expected = {
            "report": a,
            "review": b,
            "both": a and b,
            "any": a or b,
            "write": (a and rw) or (b and vw),
        }
        for suffix, jobs in [("a", first + second), ("b", second + first)]:
            files = inputs("pull_request", True, source, "")
            files["reader.yml"] = (
                files["reader.yml"].split(b"  receive:")[0] + jobs.encode()
            )
            yield bits(*flags) + suffix, files, expected


def plan():
    rows = {
        k: {"files": {n: digest(b) for n, b in files.items()}, "expected": exp}
        for k, files, exp in cases()
    }
    need(len(rows) == 256, "count")
    return {"allow": "report", "deny": "review", "rows": rows}


if __name__ == "__main__":
    path = Path(sys.argv[1])
    dump(path, plan())
    print(digest(path.read_bytes()))
