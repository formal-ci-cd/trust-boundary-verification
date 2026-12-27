"""Pair the solver lines with the CLI JSON before accepting an answer."""

import json
import re

from design539 import ensure


def log_values(s, stdout):
    body, summary = s.split("--- verification summary ---")
    ensure(summary.strip() == stdout.strip(), "CLI summary")
    ensure(
        body.count("The transition relation is total: No deadlock state exists") == 1
        and not re.search(r"(?im)^.*\b(?:error|aborting|undefined)\b", body),
        "solver diagnostic",
    )
    ensure(
        len(re.findall(r"^-- invariant FALSE +is false$", body, re.MULTILINE)) == 1,
        "initial invariant",
    )
    entries = re.findall(
        r"^-- specification (.+?) +is (true|false)$", body, re.MULTILINE
    )
    actual = {name: v == "true" for name, v in entries}
    ensure(
        len(actual) == len(entries) == body.count("-- specification ")
        and actual.pop("FALSE", None) is False,
        "query count",
    )

    def unique(pairs):
        items = dict(pairs)
        ensure(len(items) == len(pairs), "duplicate CLI key")
        return items

    cli = json.loads(stdout, object_pairs_hook=unique)
    ensure(
        cli["initial_states_nonempty"] is cli["ctl_initial_states_nonempty"] is True
        and cli["status"] in ("completed-with-unknown-coverage", "completed")
        and type(cli["exit_code"]) is int
        and cli["exit_code"] == 0,
        "CLI status",
    )
    props = cli["properties"]
    ensure(
        len(props) == len(actual)
        and {x["expression"] for x in props} == actual.keys()
        and all(actual[x["expression"]] is x["value"] for x in props),
        "raw/CLI disagreement",
    )
    return actual
