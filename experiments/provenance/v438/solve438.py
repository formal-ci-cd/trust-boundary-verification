"""Linear passes over a serial, single-name producer and independent consumers."""

import json
import sys
from pathlib import Path

from read438 import receivers, scenario, sender, yaml


def advances(step, ok, occupied, fixed, delete):
    """Local relation. Each pair is (new status, effect on the old slot)."""
    guard, overwrite, allow = step
    if guard is False or (not ok and guard != "always()"):
        return {(ok, "keep")}
    failure = ok and allow
    if occupied and not overwrite:
        return {(failure, "keep")}
    effects = {(ok, "save")}
    if not fixed:
        effects.add((failure, "empty"))
    if occupied and not delete:
        effects.add((failure, "keep"))
    return effects


def futures(steps, post, fixed, delete):
    # An entry requires files, so failed preparation contributes no entries.
    reachable = {(True, False)}
    entries = []
    for step in steps:
        following, saved = set(), set()
        for ok, occupied in reachable:
            for status, effect in advances(step, ok, occupied, fixed, delete):
                if effect == "save":
                    saved.add(status)
                following.add((status, occupied if effect == "keep" else effect == "save"))
        reachable = following
        entries.append(saved)

    # Each set contains the sender conclusions retaining the marked generation,
    # plus None if loss is possible. Once lost, that generation cannot reappear.
    suffix = {False: {False}, True: {True, False} if post and not fixed else {True}}
    for i in reversed(range(len(steps))):
        yield i, [suffix[ok] for ok in entries[i]]
        before = {False: set(), True: set()}
        for ok in before:
            for status, effect in advances(steps[i], ok, True, fixed, delete):
                before[ok].update(suffix[status] if effect == "keep" else {None})
        suffix = before


def outcomes(enabled, writer, fixed):
    labels = {"M"} if not enabled or not fixed else set()
    privileged = not writer and True in enabled
    if privileged:
        labels.add("G")
    if enabled and (not privileged or (not fixed and False in enabled)):
        labels.add("P")
    return labels


def solve(source, reader, settings):
    workflow, artifact, writer, steps, post = sender(yaml(source))
    enabled = receivers(yaml(reader), workflow, artifact)
    fixed, delete, writers = scenario(settings, writer)
    enabled[None] = set()
    result = {}
    reachable_rights = set()
    for i, saving in futures(steps, post, fixed, delete):
        surviving = set().union(*saving) - {None}
        for status in surviving:
            reachable_rights.update(enabled[status])
        for phase, entries in (("saved", saving), ("sent", [{s} for s in surviving])):
            base = f"no_delivery_object_{i}_{phase}"
            result[base] = bool(entries)
            same_initial = False
            choices = []
            for w in writers:
                per_initial = [
                    set().union(*(outcomes(enabled[s], w, fixed) for s in ends))
                    for ends in entries
                ]
                same_initial |= {"G", "P"} <= set().union(*per_initial)
                choices.extend(per_initial)
            result[base + "_same_initial"] = same_initial
            result[base + "_entry_stuck"] = any(not c for c in choices)
            for name, targets in (
                ("gain", "G"), ("plain", "P"), ("missing", "M"),
                ("gain_missing", "GM"), ("plain_missing", "PM"),
                ("both_received", "GP"), ("three", "GPM"),
            ):
                result[base + "_entry_" + name] = any(set(targets) <= c for c in choices)
    result["no_pr_object_restored"] = bool(reachable_rights)
    result["no_pr_object_restored_contents_write"] = True in reachable_rights
    result["no_pr_artifact_boundary"] = True in reachable_rights and False in writers
    return result


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit("usage: solve438.py source.yml reader.yml settings.json")
    try:
        print(json.dumps(solve(*(Path(p).read_bytes() for p in sys.argv[1:])),
                         indent=2, sort_keys=True))
    except (OSError, ValueError) as err:
        sys.exit(str(err))
