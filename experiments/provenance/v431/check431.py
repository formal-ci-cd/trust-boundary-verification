"""Check registrations using a hand-expanded table, without sender or receiver traces."""

from collections import Counter

from design431 import D, PILOT, cases, encode, sha, snapshot

PIN = "1809633efbd56095994b6069a93e2a3772b964fb50f1576233606da019813733"


def table(form, allow, keep, variable):
    # One tuple per generation. Each string is one save's possible futures.
    # S/F: still present at successful/failed send. X: erased. (): never saved.
    collision = "S" if allow else "F"
    post = "SF" if variable else "S"
    replace = ((collision if keep else "") + "X",)
    replace_post = (((post if allow else "F") if keep else "") + "X",)
    success = ("S",)
    failure = ("F",)
    either = ("S", "F")
    return {
        "NZp": [(post,), ()],
        "NN": [(collision,), ()],
        "NR": [replace, success],
        "NNR": [replace if allow else failure, (), success if allow else ()],
        "NNA": [replace, (), (either if variable else success) if allow else failure],
        "NRN": [replace, (collision,), success if allow and variable else ()],
        "NRRp": [replace_post, replace_post, (post,)],
        "NRA": [replace, replace, either if variable or (keep and not allow) else success],
    }[form]


def direct(name):
    form, bits, guards, rights, token = name.split("-")
    vary = bits[2] == "0"
    rows = table(form, bits[0] == "1", bits[1] == "0", vary)
    by_status = {
        "S": {r for g, r in zip(guards, rights, strict=True) if g in "SA"},
        "F": {r for g, r in zip(guards, rights, strict=True) if g in "FA"},
        "X": set(),
    }
    receipt = writer = False
    result = {}
    for i, saves in enumerate(rows):
        ends = set("".join(saves)) - {"X"}
        for end in ends:
            receipt |= bool(by_status[end])
            writer |= "w" in by_status[end]
        for phase, entries in (("saved", saves), ("sent", ends)):
            # G=1, P=2, M=4. Evaluate possible classes without scheduling jobs.
            masks = set()
            common = False
            for restricted in ([True, False] if token == "u" else [token == "0"]):
                joint = 0
                for options in entries:
                    mask = 0
                    for end in options:
                        eligible = by_status[end]
                        gain = restricted and "w" in eligible
                        if gain:
                            mask |= 1
                        if eligible and (not gain or (vary and "r" in eligible)):
                            mask |= 2
                        if vary or not eligible:
                            mask |= 4
                    masks.add(mask)
                    joint |= mask
                common |= (joint & 3) == 3
            base = f"no_delivery_object_{i}_{phase}"
            result[base] = bool(entries)
            result[base + "_same_initial"] = common
            result[base + "_entry_stuck"] = False
            for bits_needed, outcome in enumerate((
                "gain", "plain", "both_received", "missing",
                "gain_missing", "plain_missing", "three",
            ), 1):
                result[base + "_entry_" + outcome] = any(
                    (m & bits_needed) == bits_needed for m in masks
                )
    result["no_pr_object_restored"] = receipt
    result["no_pr_object_restored_contents_write"] = writer
    result["no_pr_artifact_boundary"] = writer and token != "1"
    return result


def check():
    registered = (D / "expected.json").read_bytes()
    if sha(registered) != PIN or encode(snapshot()) != registered:
        raise ValueError("registration mismatch")
    keys = set()
    pairs = set()
    counts = Counter()
    by_guard = Counter()
    variants = {}
    for key, inputs, actual in cases():
        other = direct(key)
        if key in keys or encode(actual) != encode(other):
            raise ValueError((key, {n: (actual.get(n), other.get(n))
                                    for n in actual.keys() | other.keys()
                                    if actual.get(n) is not other.get(n)}))
        keys.add(key)
        pairs.add((inputs["source.yml"], inputs["reader.yml"]))
        counts["answers"] += len(actual)
        if key in PILOT:
            counts["pilot_answers"] += len(actual)
        variants[key] = actual
        for i in range(inputs["source.yml"].count(b"actions/upload-artifact@v4")):
            base = f"no_delivery_object_{i}_"
            counts["generations"] += 1
            for phase in ("saved", "sent"):
                prefix = base + phase
                for suffix in ("", "_entry_gain", "_entry_plain", "_entry_missing",
                               "_same_initial", "_entry_both_received", "_entry_three"):
                    counts[phase + suffix] += actual[prefix + suffix]
            chain = [
                actual[base + "saved_entry_gain"] and actual[base + "saved_entry_plain"],
                actual[base + "saved_same_initial"],
                actual[base + "saved_entry_both_received"],
                actual[base + "sent_entry_both_received"],
            ]
            if chain != sorted(chain, reverse=True):
                raise ValueError((key, i, chain))
            counts["independent"] += chain[0]
            by_guard[key.split("-")[2]] += chain[-1]
    for key in keys:
        if key.endswith("-u"):
            closed = [variants[key[:-1] + t] for t in "01"]
            for n, result in variants[key].items():
                if result != any(row[n] for row in closed):
                    raise ValueError(("fork", key, n))
    if (len(keys), len(pairs), len(PILOT & keys), counts["generations"],
            counts["answers"]) != (4608, 384, 24, 12096, 255744):
        raise ValueError("panel size")
    print(len(keys), "settings,", len(pairs), "workflow pairs,", len(PILOT), "pilot")
    print("sent_entry_both_received by guard", dict(sorted(by_guard.items())))
    for field, value in sorted(counts.items()):
        print(field, value)


if __name__ == "__main__":
    check()
